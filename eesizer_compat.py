"""
eesizer_compat.py  --  single configuration point for the patched EEsizer notebooks.

Added in the 2026 patch set (not part of the original authors' code).

Everything that was hard-coded in the original notebooks (LLM provider, model
names, API keys, the ngspice path, sleep times between API calls, number of
iterations) is now read from environment variables, normally set in a `.env`
file in the repository root (copy `.env.example` to `.env`).

Supported providers (all through the OpenAI-compatible API, `pip install openai`):
    openai      https://api.openai.com/v1                              (OPENAI_API_KEY)
    gemini      https://generativelanguage.googleapis.com/v1beta/openai/ (GEMINI_API_KEY)
    groq        https://api.groq.com/openai/v1                         (GROQ_API_KEY)
    anthropic   https://api.anthropic.com/v1/  (OpenAI-compatible layer) (ANTHROPIC_API_KEY)
    openrouter  https://openrouter.ai/api/v1                           (OPENROUTER_API_KEY)
    ollama      http://localhost:11434/v1                              (no key needed)
    custom      any OpenAI-compatible URL given in LLM_BASE_URL
    mock        offline fake LLM for a dry run of the whole pipeline (no key, no cost)
"""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace

try:
    from dotenv import load_dotenv, find_dotenv
    # search upward from the notebook's working directory for a .env file
    load_dotenv(find_dotenv(usecwd=True), override=False)
except Exception:  # python-dotenv is optional
    pass

# --------------------------------------------------------------------------------------
# Provider presets
# --------------------------------------------------------------------------------------
PROVIDERS = {
    #            base_url                                                   key env var            default model
    "openai":     ("https://api.openai.com/v1",                              "OPENAI_API_KEY",      "gpt-6-luna"),
    "gemini":     ("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY",    "gemini-3.6-flash"),
    "groq":       ("https://api.groq.com/openai/v1",                         "GROQ_API_KEY",        "openai/gpt-oss-120b"),
    "openrouter": ("https://openrouter.ai/api/v1",                           "OPENROUTER_API_KEY",  "google/gemma-4-31b-it:free"),
    "anthropic":  ("https://api.anthropic.com/v1/",                          "ANTHROPIC_API_KEY",   "claude-sonnet-5-5"),
    "ollama":     ("http://localhost:11434/v1",                              None,                  "qwen3"),
    "custom":     (None,                                                     None,                  None),
    "mock":       (None,                                                     None,                  "mock-llm"),
}


def _env(name, default=None):
    v = os.getenv(name)
    return v if v not in (None, "") else default


def llm_config():
    """Return the active LLM configuration (read fresh from the environment)."""
    provider = _env("LLM_PROVIDER", "openai").lower()
    if provider not in PROVIDERS:
        raise ValueError(f"LLM_PROVIDER={provider!r} unknown. Use one of {list(PROVIDERS)}")
    base_url, key_var, default_model = PROVIDERS[provider]
    base_url = _env("LLM_BASE_URL", base_url)
    api_key = _env("LLM_API_KEY") or (os.getenv(key_var) if key_var else None)
    if provider == "openai" and not api_key:
        api_key = _env("CHATGPT_API_KEY")          # name used by the original 4o notebooks
    if provider in ("ollama", "custom") and not api_key:
        api_key = "not-needed"
    model = _env("LLM_MODEL", default_model)
    cfg = SimpleNamespace(
        provider=provider,
        base_url=base_url,
        api_key=api_key,
        model=model,
        tool_model=_env("LLM_TOOL_MODEL", model),     # model used for the function-calling step
        temperature=_env("LLM_TEMPERATURE"),           # None = do not send (needed for reasoning models)
        reasoning_effort=_env("LLM_REASONING_EFFORT"),  # e.g. none/low/medium/high (optional)
        max_tokens=_env("LLM_MAX_TOKENS"),             # None = provider default
        tool_mode=_env("LLM_TOOL_MODE", "auto").lower(),  # auto | chat | responses | json
        stream=_env("LLM_STREAM", "1") not in ("0", "false", "False"),
        max_retries=int(_env("LLM_MAX_RETRIES", "6")),
        timeout=float(_env("LLM_TIMEOUT", "600")),
    )
    return cfg


def describe_config():
    c = llm_config()
    key = c.api_key or ""
    masked = (key[:4] + "..." + key[-4:]) if len(key) > 12 else ("set" if key else "NOT SET")
    print(f"[eesizer_compat] provider={c.provider} model={c.model} tool_model={c.tool_model} "
          f"base_url={c.base_url} api_key={masked} tool_mode={c.tool_mode}")
    print(f"[eesizer_compat] ngspice={ngspice_path()}  max_iter={max_iterations(None)}  "
          f"sleep_scale={sleep_scale()}")
    if os.name == "nt" and not sys.flags.utf8_mode:
        print("[eesizer_compat] NOTE: on Windows set PYTHONUTF8=1 (see RUN_ON_WINDOWS.md) so that "
              "netlists containing non-ASCII characters from the LLM (e.g. 'µ') can be written.")
    if c.provider not in ("mock", "ollama", "custom") and not c.api_key:
        print("[eesizer_compat] WARNING: no API key found. Put it in .env (see .env.example).")
    return c


_client_cache = {}


def _client():
    from openai import OpenAI
    c = llm_config()
    k = (c.base_url, c.api_key, c.max_retries, c.timeout)
    if k not in _client_cache:
        kwargs = dict(api_key=c.api_key, max_retries=c.max_retries, timeout=c.timeout)
        if c.base_url:
            kwargs["base_url"] = c.base_url
        _client_cache[k] = OpenAI(**kwargs)
    return _client_cache[k]


# --------------------------------------------------------------------------------------
# Optional request parameters.  Current reasoning models (OpenAI GPT-6.x, o-series,
# many Gemini/Groq reasoning models) reject `temperature`, `max_tokens` etc., so we only
# send them when explicitly configured, and drop them automatically if the API says
# they are unsupported.
# --------------------------------------------------------------------------------------
def _optional_params(c):
    p = {}
    if c.temperature is not None:
        p["temperature"] = float(c.temperature)
    if c.reasoning_effort:
        p["reasoning_effort"] = c.reasoning_effort
    if c.max_tokens:
        p["max_completion_tokens"] = int(c.max_tokens)
    return p


_UNSUPPORTED_HINTS = ("unsupported", "not supported", "unrecognized", "unknown parameter",
                      "invalid parameter", "does not support", "extra inputs")


def _create_with_param_fallback(fn, base_kwargs, optional):
    """Call fn(**base_kwargs, **optional); on a 400 about a parameter, drop it and retry."""
    import openai, time as _time
    optional = dict(optional)
    base_kwargs = dict(base_kwargs)
    # [2026 patch] long back-off for overloaded/rate-limited servers (Gemini free tier often
    # answers 503 "model overloaded" or 429). The SDK's own retries only wait a few seconds.
    outer = int(_env("LLM_BUSY_RETRIES", "8"))
    fallback = _env("LLM_FALLBACK_MODEL", "")
    busy = 0
    while True:
        try:
            return fn(**base_kwargs, **optional)
        except (openai.InternalServerError, openai.RateLimitError,
                openai.APIConnectionError, openai.APITimeoutError) as e:
            busy += 1
            if busy == 1 or busy > outer:
                body = getattr(e, "body", None) or getattr(getattr(e, "response", None), "text", "")
                print(f"[eesizer_compat] provider says: {str(body)[:600]}")
                if isinstance(e, openai.RateLimitError) and "PerDay" in str(body):
                    print("[eesizer_compat] this is a DAILY quota: switch LLM_MODEL (or wait until it resets)")
                    if not fallback or base_kwargs.get("model") == fallback:
                        raise
                    print(f"[eesizer_compat] switching to fallback model '{fallback}'")
                    base_kwargs["model"] = fallback
                    busy = 0
                    continue
            if busy > outer:
                raise
            if fallback and busy == max(2, outer // 2) and base_kwargs.get("model") != fallback:
                print(f"[eesizer_compat] switching to fallback model '{fallback}'")
                base_kwargs["model"] = fallback
            wait = min(15 * busy, 120)
            print(f"[eesizer_compat] server busy ({type(e).__name__}); retry {busy}/{outer} in {wait}s")
            _time.sleep(wait)
            continue
        except openai.BadRequestError as e:
            msg = str(e).lower()
            dropped = False
            for name in list(optional):
                if name in msg or (name == "max_completion_tokens" and "max_tokens" in msg):
                    print(f"[eesizer_compat] provider rejected '{name}', retrying without it")
                    optional.pop(name)
                    dropped = True
                    break
            if not dropped and optional and any(h in msg for h in _UNSUPPORTED_HINTS):
                print(f"[eesizer_compat] provider rejected optional params {list(optional)}, retrying without them")
                optional = {}
                dropped = True
            if not dropped:
                raise


# --------------------------------------------------------------------------------------
# Plain text chat  (used by every notebook)
# --------------------------------------------------------------------------------------
def llm_chat_messages(messages, stream=None, model=None):
    """messages: list of {"role": "system"|"user"|"assistant", "content": str}. Returns text."""
    c = llm_config()
    if c.provider == "mock":
        out = mock_reply(messages)
        print(out)
        return out
    stream = c.stream if stream is None else stream
    client = _client()
    base = dict(model=model or c.model, messages=messages, stream=stream)
    resp = _create_with_param_fallback(client.chat.completions.create, base, _optional_params(c))
    if not stream:
        text = resp.choices[0].message.content or ""
        print(text)
        return text
    text = ""
    for chunk in resp:
        if not getattr(chunk, "choices", None):
            continue
        delta = chunk.choices[0].delta
        piece = getattr(delta, "content", None)
        if piece:
            print(piece, end="", flush=True)
            text += piece
    print()
    return text


def llm_chat(prompt, stream=None, model=None):
    """Single user-message chat, exactly like the original notebooks did it."""
    return llm_chat_messages([{"role": "user", "content": prompt}], stream=stream, model=model)


# --------------------------------------------------------------------------------------
# Function / tool calling  (used by the gpt_openai and gemini notebooks)
# Returns an object shaped like an OpenAI chat-completion response, so the original
# `extract_tool_data(tool)` code (tool.choices[0].message.tool_calls[i].function.arguments)
# keeps working regardless of which API path was used.
# --------------------------------------------------------------------------------------
def _fake_completion(arg_list, name="universal_circuit_tool"):
    calls = [SimpleNamespace(id=f"call_{i}", type="function",
                             function=SimpleNamespace(name=name, arguments=json.dumps(a)))
             for i, a in enumerate(arg_list)]
    msg = SimpleNamespace(role="assistant", content=None, tool_calls=calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="tool_calls")])


def _tool_via_chat(prompt, tools, c):
    base = dict(model=c.tool_model, messages=[{"role": "user", "content": prompt}],
                tools=tools, tool_choice="required", stream=False)
    opt = _optional_params(c)
    # OpenAI GPT-6 Luna only allows function calling in Chat Completions with reasoning_effort=none
    if c.provider == "openai" and "reasoning_effort" not in opt:
        opt["reasoning_effort"] = "none"
    import openai
    try:
        resp = _create_with_param_fallback(_client().chat.completions.create, base, opt)
    except openai.BadRequestError as e:
        if "tool_choice" not in str(e).lower() and "forced" not in str(e).lower():
            raise
        print("[eesizer_compat] provider rejected tool_choice='required', retrying with 'auto'")
        base["tool_choice"] = "auto"
        resp = _create_with_param_fallback(_client().chat.completions.create, base, opt)
    if not resp.choices or not resp.choices[0].message.tool_calls:
        raise RuntimeError("model returned no tool calls")
    return resp


def _tool_via_responses(prompt, tools, c):
    rtools = []
    for t in tools:
        f = t["function"]
        rtools.append({"type": "function", "name": f["name"], "description": f.get("description", ""),
                       "parameters": f.get("parameters", {"type": "object", "properties": {}})})
    base = dict(model=c.tool_model, input=prompt, tools=rtools, tool_choice="required")
    opt = {}
    if c.reasoning_effort:
        opt["reasoning"] = {"effort": c.reasoning_effort}
    resp = _create_with_param_fallback(_client().responses.create, base, opt)
    args = []
    for item in resp.output:
        if getattr(item, "type", None) == "function_call":
            try:
                args.append(json.loads(item.arguments))
            except Exception:
                args.extend(json.loads("[" + item.arguments.replace("}{", "},{") + "]"))
    if not args:
        raise RuntimeError("model returned no function calls")
    return _fake_completion(args, rtools[0]["name"])


def _tool_via_json(prompt, tools, c):
    """Fallback for models/providers without tool calling: ask for the calls as JSON text."""
    schema = json.dumps(tools[0]["function"]["parameters"], indent=1)
    p = (prompt + "\n\nYou must answer ONLY with a JSON object of the form "
         '{"tool_calls": [ {...arguments...}, {...} ]} where every element is one call of the tool '
         f"'{tools[0]['function']['name']}' with arguments matching this JSON schema:\n{schema}\n"
         "Make one call per analysis_type that is needed. No explanation, no markdown.")
    text = llm_chat(p, stream=False, model=c.tool_model)
    data = parse_json_loose(text)
    calls = data.get("tool_calls", data) if isinstance(data, dict) else data
    if isinstance(calls, dict):
        calls = [calls]
    calls = [x.get("arguments", x) if isinstance(x, dict) else x for x in calls]
    return _fake_completion(calls, tools[0]["function"]["name"])


_SIM_OF_ANALYSIS = {"ac_gain": "ac", "bandwidth": "ac", "unity_bandwidth": "ac", "phase_margin": "ac",
                    "cmrr_tran": "ac", "output_swing": "dc", "offset": "dc", "ICMR": "dc", "icmr": "dc",
                    "tran_gain": "transient", "power": "transient", "thd_input_range": "transient"}


def _normalize_tool_args(resp):
    """The original parser needs 'simulation_type' AND 'simulation_tool' in every call
    (KeyError otherwise), but the schema marks nothing as required and newer models often
    omit fields.  Fill in what is missing; drop calls that carry no information."""
    fixed = []
    for tc in resp.choices[0].message.tool_calls:
        try:
            a = json.loads(tc.function.arguments)
        except Exception:
            fixed.append(tc)
            continue
        items = a if isinstance(a, list) else [a]
        for d in items:
            if not isinstance(d, dict):
                continue
            d = dict(d)
            name = d.pop("name", None)
            if name and "analysis_type" not in d and "simulation_type" not in d:
                if name.endswith("_simulation"):
                    d["simulation_type"] = {"trans": "transient"}.get(name.split("_")[0], name.split("_")[0])
                elif name != "run_ngspice":
                    d["analysis_type"] = name
            if "analysis_type" in d and isinstance(d["analysis_type"], str) and "simulation_type" not in d:
                first = d["analysis_type"].split(",")[0].strip()
                d["simulation_type"] = _SIM_OF_ANALYSIS.get(first, "ac")
            if "simulation_type" not in d:
                continue
            d.setdefault("simulation_tool", "run_ngspice")
            fixed.append(SimpleNamespace(id=tc.id, type="function",
                                         function=SimpleNamespace(name=tc.function.name, arguments=json.dumps(d))))
    resp.choices[0].message.tool_calls = fixed
    return resp


def llm_tool_call(prompt, tools):
    return _normalize_tool_args(_llm_tool_call(prompt, tools))


def _llm_tool_call(prompt, tools):
    c = llm_config()
    if c.provider == "mock":
        resp = _fake_completion(mock_tool_args(prompt), tools[0]["function"]["name"])
        print("Non-streaming response (mock):")
        print([tc.function.arguments for tc in resp.choices[0].message.tool_calls])
        return resp
    mode = c.tool_mode
    if mode == "auto":
        order = ["responses", "chat", "json"] if c.provider == "openai" else ["chat", "json"]
    else:
        order = [mode] + [m for m in ("chat", "json") if m != mode]
    last = None
    for m in order:
        try:
            fn = {"chat": _tool_via_chat, "responses": _tool_via_responses, "json": _tool_via_json}[m]
            resp = fn(prompt, tools, c)
            print(f"Non-streaming response (tool mode = {m}):")
            print([tc.function.arguments for tc in resp.choices[0].message.tool_calls])
            return resp
        except Exception as e:  # try the next strategy
            print(f"[eesizer_compat] tool mode '{m}' failed: {e}")
            last = e
    raise RuntimeError(f"All tool-calling strategies failed: {last}")


# --------------------------------------------------------------------------------------
# LangChain adapter (replaces ChatBedrock in the Claude notebook)
# --------------------------------------------------------------------------------------
def get_langchain_llm():
    from langchain_core.messages import AIMessage
    from langchain_core.runnables import RunnableLambda

    def _role(m):
        t = getattr(m, "type", "human")
        return {"system": "system", "ai": "assistant"}.get(t, "user")

    def _invoke(prompt_value):
        msgs = prompt_value.to_messages() if hasattr(prompt_value, "to_messages") else prompt_value
        if isinstance(msgs, str):
            msgs = [{"role": "user", "content": msgs}]
        else:
            msgs = [{"role": _role(m), "content": m.content} for m in msgs]
        if _env("LLM_NO_SYSTEM_ROLE") == "1":   # some providers/models reject system messages
            merged = "\n\n".join(f"{m['role']}: {m['content']}" for m in msgs)
            msgs = [{"role": "user", "content": merged}]
        return AIMessage(content=llm_chat_messages(msgs, stream=False))

    return RunnableLambda(_invoke)


# --------------------------------------------------------------------------------------
# Robust JSON parsing of LLM answers (new models like to wrap JSON in ```json fences,
# add a sentence before it, or use single quotes)
# --------------------------------------------------------------------------------------
def parse_json_loose(text):
    if hasattr(text, "content"):
        text = text.content
    if isinstance(text, dict):
        text = text.get("text", text)
    if not isinstance(text, str):
        return text
    s = text.strip()
    m = re.search(r"```(?:json|JSON)?\s*(.*?)```", s, re.S)
    if m:
        s = m.group(1).strip()
    for candidate in (s, _outer_json(s)):
        if not candidate:
            continue
        try:
            return json.loads(candidate)
        except Exception:
            pass
        try:
            return ast.literal_eval(candidate)
        except Exception:
            pass
    raise ValueError(f"Could not parse JSON from LLM output:\n{text[:500]}")


def _outer_json(s):
    starts = [i for i in (s.find("{"), s.find("[")) if i >= 0]
    if not starts:
        return None
    i = min(starts)
    close = "}" if s[i] == "{" else "]"
    j = s.rfind(close)
    return s[i:j + 1] if j > i else None


# Target names the optimisation loop looks up in globals(); models sometimes invent
# other names, which would silently disable that target.  Map common aliases.
TARGET_ALIASES = {
    "ac_gain_target": ["gain_target", "dc_gain_target", "ac_gain", "open_loop_gain_target", "small_signal_gain_target"],
    "transient_gain_target": ["tran_gain_target", "transient_gain", "large_signal_gain_target"],
    "output_swing_target": ["swing_target", "output_voltage_swing_target", "output_swing"],
    "input_offset_target": ["offset_target", "input_offset_voltage_target", "offset_voltage_target", "input_offset"],
    "input_common_mode_range_target": ["icmr_target", "input_common_mode_voltage_range_target", "common_mode_range_target", "input_cm_range_target", "ICMR_target"],
    "unity_bandwidth_target": ["unity_gain_bandwidth_target", "ugbw_target", "ugb_target", "unity_bandwidth", "gbw_target"],
    "bandwidth_target": ["bw_target", "3db_bandwidth_target"],
    "phase_margin_target": ["pm_target", "phase_margin"],
    "power_target": ["power_consumption_target", "power"],
    "cmrr_target": ["common_mode_rejection_ratio_target", "CMRR_target", "cmrr"],
    "thd_target": ["total_harmonic_distortion_target", "THD_target", "thd"],
}


def normalize_targets(target_values_text, keep_gain_target=False):
    """Parse the target-value answer and return JSON text with canonical key names.
    keep_gain_target=True for the 4o / 4o-mini notebooks that use 'gain_target'."""
    data = parse_json_loose(target_values_text)
    items = data.get("target_values", data) if isinstance(data, dict) else data
    if isinstance(items, dict):
        items = [items]
    merged = {}
    for d in items:
        if isinstance(d, dict):
            merged.update(d)
    out = dict(merged)
    lower = {k.lower(): k for k in merged}
    for canon, aliases in TARGET_ALIASES.items():
        if canon in out:
            continue
        if keep_gain_target and canon == "ac_gain_target":
            continue
        for a in aliases:
            if a.lower() in lower:
                out[canon] = merged[lower[a.lower()]]
                break
    if keep_gain_target and "gain_target" not in out:
        for a in ("ac_gain_target", "dc_gain_target"):
            if a in out:
                out["gain_target"] = out[a]
                break
    print(f"[eesizer_compat] parsed targets: {out}")
    return json.dumps({"target_values": [out]})


# --------------------------------------------------------------------------------------
# ngspice, folders, pacing
# --------------------------------------------------------------------------------------
def ngspice_path():
    """NGSPICE_PATH from .env, else ngspice_con / ngspice on PATH, else the default Windows install.
    On Windows the *console* binary ngspice_con.exe must be used for batch mode (-b);
    ngspice.exe is the GUI build and its output cannot be captured."""
    p = _env("NGSPICE_PATH")
    if p:
        return p
    for name in ("ngspice_con", "ngspice"):
        w = shutil.which(name)
        if w:
            return w
    for cand in (r"C:\Spice64\bin\ngspice_con.exe", r"C:\Program Files\Spice64\bin\ngspice_con.exe",
                 r"C:\Spice\bin\ngspice_con.exe"):
        if os.path.exists(cand):
            return cand
    return "ngspice"


def run_ngspice_batch(cir_file):
    """Run `ngspice -b cir_file`, return CompletedProcess.  Raises a clear error if not found."""
    exe = ngspice_path()
    try:
        return subprocess.run([exe, "-b", cir_file], capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise FileNotFoundError(
            f"ngspice executable not found ({exe!r}). Install ngspice and set NGSPICE_PATH in .env, "
            r"e.g. NGSPICE_PATH=C:\Spice64\bin\ngspice_con.exe")


def ensure_dirs(*dirs):
    for d in dirs:
        os.makedirs(d, exist_ok=True)


def mirror_models(dst="output"):
    """Copy the transistor model files (ptm_*.txt, 180nm_bulk.txt) next to the netlists that
    are written into `dst`, so `.include 'ptm_90.txt'` resolves no matter whether ngspice
    searches the netlist folder or the working folder (behaviour differs between builds)."""
    import glob
    os.makedirs(dst, exist_ok=True)
    for f in glob.glob("ptm_*.txt") + glob.glob("*nm_bulk.txt"):
        target = os.path.join(dst, os.path.basename(f))
        if not os.path.exists(target):
            shutil.copy(f, target)


def sleep_scale():
    c = _env("LLM_PROVIDER", "openai").lower()
    return float(_env("LLM_SLEEP_SCALE", "0" if c == "mock" else "1"))


def llm_sleep(seconds):
    """The original code sleeps 10-60 s between calls to stay under rate limits.
    Scale with LLM_SLEEP_SCALE (0 = no waiting)."""
    s = seconds * sleep_scale()
    if s > 0:
        time.sleep(s)


def max_iterations(default):
    v = _env("EESIZER_MAX_ITER")
    return int(v) if v else default


# --------------------------------------------------------------------------------------
# Mock LLM: deterministic offline answers so the complete pipeline (task decomposition,
# tool selection, ngspice runs, metric extraction, optimisation loop, CSV, plots) can be
# tested without any API key.  The "optimiser" simply nudges transistor sizes; it is NOT
# expected to meet the specs.
# --------------------------------------------------------------------------------------
_SPEC_PATTERNS = [
    ("output_swing_target", r"output swing (?:above|bigger than|larger than|greater than|of)\s*([-+]?[\d.]+)\s*V?", "V"),
    ("input_offset_target", r"(?:input )?offset (?:smaller than|below|less than)\s*([-+]?[\d.]+)\s*V?", "V"),
    ("input_common_mode_range_target", r"(?:input )?common mode (?:voltage )?range (?:bigger than|above|larger than|greater than)\s*([-+]?[\d.]+)", "V"),
    ("unity_bandwidth_target", r"unity (?:gain )?bandwidth (?:above|bigger than|larger than|greater than)\s*([-+]?[\d.]+)\s*(?:Hz)?", "Hz"),
    ("bandwidth_target", r"(?<!unity )(?<!unity gain )bandwidth (?:above|bigger than|larger than|greater than)\s*([-+]?[\d.]+)\s*(?:Hz)?", "Hz"),
    ("phase_margin_target", r"phase margin (?:bigger than|above|larger than|greater than|of)\s*([-+]?[\d.]+)", "degree"),
    ("power_target", r"power (?:smaller than|below|less than)\s*([-+]?[\d.]+)\s*W?", "W"),
    ("cmrr_target", r"cmrr (?:bigger than|above|larger than|greater than)\s*([-+]?[\d.]+)", "dB"),
    ("thd_target", r"thd (?:small(?:er)? than|below|less than)\s*([-+]?[\d.]+)", "dB"),
]


def _parse_specs(q):
    ql = q.lower()
    t = {}
    for key, pat, unit in _SPEC_PATTERNS:
        m = re.search(pat, ql)
        if m:
            t[key] = f"{m.group(1)}{unit}"
    m = re.search(r"ac gain and transient gain above\s*([\d.]+)", ql)
    if m:
        t["ac_gain_target"] = t["transient_gain_target"] = f"{m.group(1)}dB"
    else:
        m = re.search(r"(?<!transient )gain (?:above|bigger than|of)\s*([\d.]+)", ql)
        if m:
            t["gain_target"] = t["ac_gain_target"] = f"{m.group(1)}dB"
        m = re.search(r"transient gain (?:above|bigger than)\s*([\d.]+)", ql)
        if m:
            t["transient_gain_target"] = f"{m.group(1)}dB"
    return t


_ANALYSIS_FOR_TARGET = {
    "ac_gain_target": ("ac", "ac_gain"), "gain_target": ("ac", "ac_gain"),
    "bandwidth_target": ("ac", "bandwidth"), "unity_bandwidth_target": ("ac", "unity_bandwidth"),
    "phase_margin_target": ("ac", "phase_margin"), "transient_gain_target": ("transient", "tran_gain"),
    "power_target": ("transient", "power"), "thd_target": ("transient", "thd_input_range"),
    "cmrr_target": ("ac", "cmrr_tran"), "output_swing_target": ("dc", "output_swing"),
    "input_offset_target": ("dc", "offset"), "input_common_mode_range_target": ("dc", "ICMR"),
}


def _human_part(text):
    idx = max(text.lower().rfind("human:"), text.rfind("Question:"))
    return text[idx:] if idx >= 0 else text


def _needed(text):
    specs = _parse_specs(_human_part(text))
    seen, out = set(), []
    for k in specs:
        sa = _ANALYSIS_FOR_TARGET[k]
        if sa not in seen:
            seen.add(sa)
            out.append(sa)
    # keep the ac/dc/transient groups together, like a model would
    order = {"dc": 0, "ac": 1, "transient": 2}
    out.sort(key=lambda x: order[x[0]])
    _skip = {x.strip().lower() for x in os.getenv("MOCK_SKIP_ANALYSES", "").split(",") if x.strip()}  # test hook: imitate an LLM that leaves tools out of its plan
    if _skip:
        out = [x for x in out if x[1].lower() not in _skip]
    return out or [("ac", "ac_gain"), ("ac", "bandwidth"), ("ac", "phase_margin")]


def mock_tool_args(prompt):
    return [{"simulation_type": s, "analysis_type": a, "simulation_tool": "run_ngspice"} for s, a in _needed(prompt)]


def _mock_resize(netlist, factor=1.15):
    def scale(m):
        val, unit = float(m.group(2)), m.group(3)
        return f"{m.group(1)}{val * factor:.4g}{unit}"
    lines = []
    for ln in netlist.splitlines():
        if re.match(r"^\s*M", ln, re.I):
            ln = re.sub(r"(\b[Ww]\s*=\s*)([\d.]+)([a-zA-Z]*)", scale, ln)
        lines.append(ln)
    return "\n".join(lines)


def mock_reply(messages):
    if isinstance(messages, str):
        messages = [{"role": "user", "content": messages}]
    full = "\n".join(m["content"] for m in messages)
    human = messages[-1]["content"] if len(messages) > 1 else _human_part(full)
    low = full.lower()
    if "reply with exactly this json" in low:
        return '{"status": "ok"}'
    if "decomposit tasks" in low:
        q = re.search(r"Question:\s*(.*?)(?:,?\s*\"?\s*\n?\s*Netlist:|$)", human, re.S)
        q = q.group(1).strip().strip('"') if q else human
        spec = q.split("with", 1)[-1].strip()
        return json.dumps({"questions": [
            {"type_question": "Analyze this netlist and tell me the type of the circuit."},
            {"node_question": "This is a Spice netlist. Tell me the input and output node name. And the input voltage source name."},
            {"sim_question": "This is a Spice netlist for a circuit. Simulate it and give me the performance: " + spec},
            {"sizing_question": "Modify the parameter in the netlist. I want " + spec},
        ]})
    if "required to get the target value" in low or "extract target circuit performance values" in low:
        return json.dumps({"target_values": [_parse_specs(_human_part(full))]})
    if "identify the circuit type" in low:
        return "This is a CMOS operational amplifier (mock answer)."
    if "find the circuit output nodes" in low:
        src = "Vid" if re.search(r"^\s*Vid\b", full, re.M) else "Vin"
        return json.dumps({"nodes": [{"input_node": "in1"}, {"input_node": "in2"},
                                     {"output_node": "out"}, {"source_name": src}]})
    if '"tool_calls"' in full or "tool_calls" in low:
        trans_name = "trans_simulation" if "trans_simulation" in full else "transient_simulation"
        names, sims = [], []
        if "#extract_functions" in low:
            names.append("extract_code")
        needed = _needed(full)
        for s, _ in needed:
            n = {"dc": "dc_simulation", "ac": "ac_simulation", "transient": trans_name}[s]
            if n not in sims and "#extract_functions" not in low:
                sims.append(n)
        names += sims + ["run_ngspice"] + [a for _, a in needed]
        return json.dumps({"tool_calls": [{"name": n} for n in names]})
    if "decide which tools to use" in low:
        return "Doing the simulations needed for: " + _human_part(full)
    if "optimized netlist" in low or "modified netlist" in low or "''' '''" in full:
        m = re.search(r"Netlist:\s*(.*?\n[ \t]*\.end\b)", full, re.S)
        net = m.group(1) if m else ""
        _net = _mock_resize(net)
        if os.getenv("MOCK_DROP_END"):  # test hook: imitate an LLM that omits .end
            _net = re.sub(r"(?im)^[ \t]*\.end[ \t]*$", "", _net)
        if os.getenv("MOCK_DROP_CONTROL"):  # test hook: imitate an LLM that drops the simulation (.control) blocks
            _net = re.sub(r"(?is)\.control.*?\.endc", "", _net)
        return ("According to the suggestion (mock), I increase all W by 15%.\n'''\n"
                + _net + "\n'''")
    return "Mock analysis: increasing W of the differential pair should increase gain (mock answer)."
