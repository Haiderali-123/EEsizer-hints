"""
Applies the 2026 compatibility patch to the ORIGINAL EEsizer notebooks.
Run once from the repo root:  python tools/patch_notebooks.py
Every change is an exact text replacement that must match, so the script documents
precisely what was changed.  Prompts, circuit netlists, metric functions and the
optimisation algorithm are NOT modified.
"""
import json, re, sys, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
MARK = "# [2026 patch]"

COMPAT_IMPORT = f'''
{MARK} central config (.env) for LLM provider/model/key, ngspice path, pacing
import sys, os
sys.path.insert(0, os.path.abspath('..'))
from eesizer_compat import (llm_chat, llm_tool_call, get_langchain_llm, describe_config,
                            parse_json_loose, normalize_targets, run_ngspice_batch,
                            ensure_dirs, mirror_models, llm_sleep, max_iterations as env_max_iterations)
'''

NUM_RUNS = "int((os.getenv('EESIZER_NUM_RUNS') or '1'))"


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def save(p, nb):
    for c in nb["cells"]:
        if c["cell_type"] == "code":
            c["outputs"] = []
            c["execution_count"] = None
    p.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def src(c):
    return "".join(c["source"])


def set_src(c, s):
    c["source"] = s.splitlines(keepends=True)


def rep(nb, old, new, regex=False, min_count=1):
    n = 0
    for c in nb["cells"]:
        if c["cell_type"] != "code":
            continue
        s = src(c)
        if regex:
            s2, k = re.subn(old, new, s, flags=re.S)
        else:
            k = s.count(old)
            s2 = s.replace(old, new)
        if k:
            set_src(c, s2)
            n += k
    if n < min_count:
        raise SystemExit(f"patch target not found: {old[:80]!r}")
    return n


def cell_with(nb, text):
    for c in nb["cells"]:
        if c["cell_type"] == "code" and text in src(c):
            return c
    raise SystemExit(f"cell not found: {text!r}")


def common(nb, dirs):
    # imports: drop unused cloud SDKs (boto3, requests, langchain_aws) and add the compat module
    rep(nb, "import boto3\n", "", min_count=0)
    rep(nb, "import requests\n", "", min_count=0)
    c0 = nb["cells"][0]
    extra = COMPAT_IMPORT + (f"ensure_dirs({', '.join(repr(d) for d in dirs)})\n" if dirs else "")
    set_src(c0, src(c0).rstrip() + "\n" + extra)
    # rate-limit pauses and iteration budget become configurable
    rep(nb, "time.sleep(", "llm_sleep(")
    rep(nb, r"max_iterations = (\d+)", r"max_iterations = env_max_iterations(\1)  " + MARK, regex=True)
    rep(nb, "results = run_multiple_optimizations(target_values, sim_netlist)",
        f"results = run_multiple_optimizations(target_values, sim_netlist, num_runs={NUM_RUNS})  {MARK}")


# ---------------------------------------------------------------- gpt_openai + gemini
def patch_new_style(path, original_models):
    nb = load(path)
    common(nb, ["output", "output/90nm", "output/90nm/netlist_cs_o3", "output/netlist_g13"])
    c0 = nb["cells"][0]
    set_src(c0, src(c0) + "mirror_models('output')\n")
    # .env loading cell
    c = cell_with(nb, "load_dotenv()")
    set_src(c, f"{MARK} provider / model / API key now come from the .env file in the repo root\n"
               f"# (copy .env.example to .env).  Originally: {original_models}\n"
               "cfg = describe_config()\n")
    # plain chat helper
    c = cell_with(nb, "def make_chat_completion_request(prompt):")
    set_src(c, f'''def make_chat_completion_request(prompt):
    {MARK} was: OpenAI client with a hard-coded, now retired model ({original_models}).
    # Model, provider and optional temperature/reasoning settings now come from .env.
    print("Making ChatCompletion request with streaming enabled...")
    try:
        return " " + llm_chat(prompt)
    except Exception as e:
        print("Error making API call:", e)
        raise
''')
    # function-calling helper: keep the tool schema, replace the API call
    c = cell_with(nb, "def make_chat_completion_request_function(prompt):")
    s = src(c)
    s = re.sub(r"\n    client = OpenAI\(.*?\)\n", "\n", s, count=1, flags=re.S)
    s, k = re.subn(r"\n    try:\n        response = client\.chat\.completions\.create\(.*?\n        return\n",
                   f"\n    {MARK} tool call through eesizer_compat (Responses API / chat tools / JSON fallback)\n"
                   "    response = llm_tool_call(prompt, tools)\n", s, flags=re.S)
    assert k == 1, "tool-call block not found"
    s = s.replace('    print("Non-streaming response:")\n    print(response)\n', "")
    set_src(c, s)
    # ngspice path
    rep(nb, "result = subprocess.run(['/home/chang/Documents/test/ngspice-44.2/release/src/ngspice', '-b', f'output/{filename}.cir'], capture_output=True, text=True)",
        f"result = run_ngspice_batch(f'output/{{filename}}.cir')  {MARK} was a hard-coded Linux path")
    # tolerant JSON parsing of model answers
    rep(nb, "tasks_output = json.loads(tasks)", f"tasks_output = parse_json_loose(tasks)  {MARK}")
    rep(nb, "node_name = json.loads(nodes)", f"node_name = parse_json_loose(nodes)  {MARK}")
    rep(nb, "target_output = json.loads(target_values)",
        f"target_output = json.loads(normalize_targets(target_values))  {MARK} canonical target names")
    # crash when no THD target was given (np.abs(None))
    rep(nb, "thd_target = -np.abs(extract_number(globals().get('thd_target', '0')) if 'thd_target' in globals() else None)",
        f"thd_target = -np.abs(extract_number(globals().get('thd_target', '0'))) if 'thd_target' in globals() else None  {MARK}")
    # gemini notebook plotted a CSV that it never writes
    rep(nb, "pd.read_csv('output/g13.csv')", f"pd.read_csv('output/90nm/g2_o3.csv')", min_count=0)
    save(path, nb)


# ---------------------------------------------------------------- claude (LangChain)
def patch_claude(path):
    nb = load(path)
    rep(nb, "from langchain_aws import ChatBedrock\n", "")
    common(nb, ["g13"])
    rep(nb, r"llm = ChatBedrock\(.*?\n\)\n",
        f"{MARK} was ChatBedrock(model_id='anthropic.claude-3-5-sonnet-20240620-v1:0') on AWS Bedrock (retired).\n"
        "# Now any OpenAI-compatible provider/model from .env, wrapped as a LangChain runnable.\n"
        "cfg = describe_config()\nllm = get_langchain_llm()\n", regex=True)
    rep(nb, "result = subprocess.run(['ngspice', '-b', f'{filename}.cir'], capture_output=True, text=True)",
        f"result = run_ngspice_batch(f'{{filename}}.cir')  {MARK}")
    rep(nb, "tasks_output = json.loads(tasks.content)", f"tasks_output = parse_json_loose(tasks.content)  {MARK}")
    rep(nb, "node_name =  json.loads(node.content)", f"node_name = parse_json_loose(node.content)  {MARK}")
    rep(nb, "tool_chain = json.loads(tools.content)", f"tool_chain = parse_json_loose(tools.content)  {MARK}")
    rep(nb, "tools = json.loads(modified_tools.content)", f"tools = parse_json_loose(modified_tools.content)  {MARK}")
    rep(nb, "target_output = json.loads(target_values.content)",
        f"target_output = json.loads(normalize_targets(target_values.content))  {MARK}")
    rep(nb, "pd.read_csv('g7.csv')", "pd.read_csv('g13.csv')")
    rep(nb, "pd.read_csv('output/g7.csv')", "pd.read_csv('g13.csv')")
    save(path, nb)


# ---------------------------------------------------------------- 4o / 4o-mini
def patch_4o(path, model, csv_name):
    nb = load(path)
    common(nb, [])
    c = cell_with(nb, "class OpenAIGPT:")
    set_src(c, f'''{MARK} was: OpenAI client with model_id="{model}" (retired) and CHATGPT_API_KEY.
# Same interface (llm.execute(prompt) -> {{"text": ...}}), model/provider now from .env.
class OpenAIGPT:
    def __init__(self, model_id=None, **kwargs):
        self.model_id = model_id  # None = LLM_MODEL from .env

    def execute(self, prompt, max_tokens=4096):
        text = llm_chat(prompt, stream=False, model=self.model_id)
        return {{"text": text, "input_tokens": None, "output_tokens": None}}

cfg = describe_config()
llm = OpenAIGPT()
''')
    rep(nb, "result = subprocess.run(['ngspice', '-b', 'netlist.cir'], capture_output=True, text=True)",
        f"result = run_ngspice_batch('netlist.cir')  {MARK}")
    rep(nb, 'tasks_output = json.loads(tasks["text"])', f'tasks_output = parse_json_loose(tasks["text"])  {MARK}')
    rep(nb, 'node_name =  json.loads(node["text"])', f'node_name = parse_json_loose(node["text"])  {MARK}')
    rep(nb, 'tool_chain = json.loads(tools["text"])', f'tool_chain = parse_json_loose(tools["text"])  {MARK}')
    rep(nb, 'tools = json.loads(modified_tools["text"])', f'tools = parse_json_loose(modified_tools["text"])  {MARK}')
    rep(nb, 'target_output = json.loads(target_values["text"])',
        f'target_output = json.loads(normalize_targets(target_values["text"], keep_gain_target=True))  {MARK}')
    rep(nb, "pd.read_csv('ota_results_history_4o.csv')", f"pd.read_csv('{csv_name}')")
    save(path, nb)


# ---------------------------------------------------------------- variation / monte carlo
def patch_mc(path):
    nb = load(path)
    rep(nb, "cir_file = 'a7_current_mc.cir'", f"cir_file = 'a5.cir'  {MARK} 'a7_current_mc.cir' is not in the repo")
    rep(nb, "monte_carlo('a7_current_mc.cir',50)", f"monte_carlo(cir_file, 50)  {MARK}")
    nb["cells"].append({"cell_type": "markdown", "metadata": {}, "source": [
        "## [2026 patch] Simulate the variation samples (added, not in the original repo)\n",
        "The original notebook only *generates* `var1.cir ... varN.cir`. This added cell runs each sample with ngspice ",
        "and plots histograms of DC gain, unity-gain bandwidth and phase margin, similar in spirit to Fig. 13/14 of the paper. ",
        "Note: the paper's Fig. 12-14 used an extra hand-designed bias circuit and Vth sources that are not published in the repo, ",
        "so numbers will differ."]})
    nb["cells"].append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": '''# [2026 patch] added cell
import sys, os, glob
sys.path.insert(0, os.path.abspath('..'))
from eesizer_compat import run_ngspice_batch
import numpy as np
import matplotlib.pyplot as plt

def ac_metrics(dat='output_ac.dat'):
    d = np.genfromtxt(dat, skip_header=1)
    f, v = d[:, 0], d[:, 1] + 1j * d[:, 2]
    g = 20 * np.log10(np.abs(v))
    ph = np.degrees(np.unwrap(np.angle(v)))
    gain = g[0]
    idx = np.where(g >= 0)[0]
    ugbw = f[idx[-1]] if len(idx) else 0.0
    i0 = np.argmin(np.abs(g))
    pm = 180 - abs(ph[i0] - ph[0])
    return gain, ugbw, pm

rows = []
files = sorted(glob.glob('var*.cir'), key=lambda s: int(''.join(ch for ch in s if ch.isdigit())))
for fcir in files:
    if os.path.exists('output_ac.dat'):
        os.remove('output_ac.dat')
    run_ngspice_batch(fcir)
    if os.path.exists('output_ac.dat'):
        rows.append((fcir, *ac_metrics()))
print(f"simulated {len(rows)} samples")
nom = None
if os.path.exists('output_ac.dat') or True:
    run_ngspice_batch(cir_file); nom = ac_metrics()
    print(f"nominal {cir_file}: gain={nom[0]:.2f} dB, UGBW={nom[1]/1e6:.2f} MHz, PM={nom[2]:.1f} deg")
if rows:
    arr = np.array([r[1:] for r in rows], dtype=float)
    fig, ax = plt.subplots(1, 3, figsize=(13, 3.5))
    for k, (lab, scale) in enumerate([('DC gain (dB)', 1), ('UGBW (MHz)', 1e6), ('Phase margin (deg)', 1)]):
        ax[k].hist(arr[:, k] / scale, bins=15, alpha=0.8)
        ax[k].set_xlabel(lab); ax[k].set_ylabel('count')
        ax[k].set_title(f"mean={np.mean(arr[:, k]/scale):.3g}, std={np.std(arr[:, k]/scale):.2g}")
    plt.tight_layout(); plt.savefig('variation_histograms.png', dpi=150); plt.show()
'''.splitlines(keepends=True)})
    save(path, nb)


if __name__ == "__main__":
    patch_new_style(ROOT / "agent_test_gpt/agent_gpt_openai.ipynb",
                    'model="o3-2025-04-16" (chat) and model="gpt-4.1" (tool call), OPENAI_API_KEY')
    patch_new_style(ROOT / "agent_test_gemini/gemini_2.0.ipynb",
                    'model="gemini-2.0-flash-lite-001" (chat) and "gemini-2.0-flash" (tool call), GEMINI_API_KEY')
    patch_claude(ROOT / "agent_test_claude/agent_claude3.5.ipynb")
    patch_4o(ROOT / "agent_test_gpt/agent_4o.ipynb", "gpt-4o", "ota_results_history_4o.csv")
    patch_4o(ROOT / "agent_test_gpt/agent_4omini.ipynb", "gpt-4o-mini", "ota_results_history_mini.csv")
    patch_mc(ROOT / "variation/monte carlo.ipynb")
    print("all notebooks patched")
