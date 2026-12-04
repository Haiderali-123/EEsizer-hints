# 2026 compatibility patch - what changed and why

Base: eelab-dev/EEsizer @ `3af9421` (2026-04-23). Goal: run every notebook today, with any current LLM,
on Windows or Linux, **without changing the method** (prompts, netlists, metric functions, optimisation loop).
`tools/patch_notebooks.py` applies all notebook edits as exact text replacements (it fails loudly if a target is missing),
so it doubles as the precise change list. `patches/eesizer-2026.patch` is the full git diff. Outputs of the original
notebooks were cleared in the patched copies (see the original repo on GitHub for the authors' printed outputs).

## New files
| File | Purpose |
|---|---|
| `eesizer_compat.py` | Single config point. Reads `.env`: provider presets (OpenAI, Gemini, Anthropic, Groq, OpenRouter, Ollama, custom, mock), model, key, base URL. Chat helper (streaming), tool-calling helper (OpenAI Responses API -> chat tools -> JSON-text fallback), LangChain adapter, tolerant JSON parsing, target-name normalisation, ngspice path resolution, folder creation, configurable pauses / iterations, offline mock LLM. |
| `.env.example` | Template of the config. Copy to `.env`. |
| `requirements.txt` | The repo had none. |
| `tools/check_setup.py` | Checks packages, runs ngspice on an RC filter, optional 2-request LLM test. |
| `tools/run_notebook.py` | Headless "Run All" (`--mock`, `--iters N`, `--runs N`). |
| `tools/patch_notebooks.py` | The notebook patcher (already applied). |
| `variation/180nm_bulk.txt` | Model file `a5.cir` includes; was missing in that folder. |
| `RUN_ON_WINDOWS.md`, `RESULTS_TO_COMPARE.md`, `PATCHES.md` | Docs. |

## Notebook changes (all marked `# [2026 patch]`)
| Problem in the original | Where | Fix |
|---|---|---|
| Retired models hard-coded: `o3-2025-04-16` + `gpt-4.1` (shut down 11 Dec 2026 / 14 Jan 2027), `gemini-2.0-flash(-lite-001)` (shut down 1 Jun 2026), `gpt-4o`, `gpt-4o-mini` (14 Jan 2027), Bedrock `anthropic.claude-3-5-sonnet-20240620-v1:0` (retired on the Anthropic API 28 Oct 2025; Legacy on Bedrock with EOL Nov 2026 in several regions) | all agent notebooks | Calls go through `eesizer_compat` (`llm_chat`, `llm_tool_call`, `get_langchain_llm`); model/provider from `.env`. |
| `temperature=1/0.7/0.5`, `max_tokens` always sent; current reasoning models reject them | gpt_openai, gemini | Only sent if set in `.env`; dropped automatically on "unsupported parameter" errors. |
| Function calling via Chat Completions: current OpenAI GPT-6.x models need the Responses API (or `reasoning_effort=none`) for tools | gpt_openai, gemini | Responses API first for OpenAI, then chat tools, then JSON-text fallback; result returned in the old response shape so `extract_tool_data()` is unchanged. Missing `simulation_tool` / `simulation_type` fields (KeyError in the original parser) are filled in. |
| `json.loads()` on raw model text fails when newer models wrap JSON in ```json fences or add a sentence | all agent notebooks | `parse_json_loose()` (fences, surrounding text, single quotes). |
| Target names invented by the model (e.g. `icmr_target`) silently disable that spec | all agent notebooks | `normalize_targets()` maps common aliases to the names the loop reads; prints the parsed targets. |
| ngspice path hard-coded to `/home/chang/Documents/test/ngspice-44.2/release/src/ngspice` | gpt_openai, gemini | `run_ngspice_batch()`: `NGSPICE_PATH`, else `ngspice_con`/`ngspice` on PATH, else `C:\Spice64\bin\ngspice_con.exe`. Same for the plain `'ngspice'` calls in the other notebooks. |
| Output folders `output/90nm`, `output/90nm/netlist_cs_o3`, `output/netlist_g13`, `g13` never created -> FileNotFoundError | gpt_openai, gemini, claude | `ensure_dirs(...)` in the first cell; model files mirrored into `output/`. |
| `thd_target = -np.abs(... else None)` crashes when no THD target | gpt_openai, gemini | Parenthesis moved. |
| Plot cells read CSVs the notebook never writes (`output/g13.csv`, `g7.csv`, `ota_results_history_4o.csv` in the mini notebook) | gemini, claude, 4omini | Point to the CSV the notebook writes. |
| Unused `import boto3`, `import requests`, `from langchain_aws import ChatBedrock` (extra installs, AWS creds) | all | Removed. |
| Fixed 10-60 s `time.sleep` between calls; fixed iteration count; 1 attempt | all agent notebooks | `llm_sleep()` scaled by `LLM_SLEEP_SCALE`; `EESIZER_MAX_ITER`; `EESIZER_NUM_RUNS`. Defaults = original behaviour. |
| Monte-Carlo notebook refers to `a7_current_mc.cir` (not in repo) and never simulates the samples | variation | Uses `a5.cir`; added a cell that simulates all samples and plots histograms. |

## Known issues left unchanged (to stay faithful to the paper)
* `stat_power()` multiplies by 1.8 V even for the 1.2 V circuit (the paper's power numbers include it).
* Measurement sweeps are hard-coded for a 1.2 V supply (90 nm). 180/130 nm runs need manual edits (see RESULTS_TO_COMPARE.md section 4).
* Claude notebook (older code) prints `tran_gain result: <function tran_gain ...>` (prints the function, not the value) and its AC-gain measurement differs from the newer notebooks.
* The pass flags are initialised with an odd `x not in globals()` test; harmless because they are recomputed every iteration.
* Digital-circuit (INV/NAND/XOR/oscillator) metrics and the R-load notebook used for Fig. 8 are not in the repo.

## Stale / flat measurements fix (tools/patch_stale_measure.py)
Symptom: Output swing, input range (and offset) were flat across all iterations and did not match the initial-circuit values.
Cause: `optimization()` kept the previous iteration's numbers. Specs the LLM left out of its tool plan were measured once
(by the earlier auto-measure patch) and then frozen; iteration 0 was left empty for the same reason.
Fix (gemini_2.0.ipynb and agent_gpt_openai.ipynb): values reset every iteration; the tool plan is completed (all 3 simulations,
run_ngspice, all CSV metrics) for iteration 0 and every iteration; the .control blocks are re-attached to every LLM netlist;
`run_ngspice` deletes the .dat files it will write; each measurement is wrapped in try/except; plot target bands come from the
notebook's own targets (were hard-coded for a 1.8 V design).

## Novelty: sensitivity-guided prompting (tools/patch_hints.py -> agent_test_gemini/gemini_hint.ipynb)
`gemini_2.0.ipynb` is untouched. `python tools/patch_hints.py` writes `gemini_hint.ipynb` from it by exact text replacements
(fails loudly if a target is missing). Details and how to run: `HINTS_README.md`.
| Change | Where |
|---|---|
| New code cell (`tools/hints_cell.py`): `sensitivity_hints(netlist, targets)` perturbs W (optionally L) of each transistor group by +5 %, runs ngspice + the loop's metric functions in a scratch folder (`output/hints_scratch`), returns a text table of metric deltas, the failing goals and the most effective levers. `EESIZER_HINTS`, `EESIZER_HINT_*` settings. | in front of the `optimization()` cell |
| `optimization()`: table computed at the top of every iteration for the current netlist and inserted into the *optimising* and *sizing* prompts (`{hint_text}`); table logged to `output/90nm/hint_log.txt`, full sizing prompt to `hints_last_sizing_prompt.txt`. The 3 LLM calls per iteration are unchanged. | `optimization()` cell |
| CSV goes to `output/90nm/g2_o3_hints.csv` (hints on) or `g2_o3_nohints.csv` (`EESIZER_HINTS=0`), same columns + `hints`, `hint_sims`, `hint_time_s`. Baseline `g2_o3.csv` is never written. | end of `optimization()` |
| Plot cell reads that CSV and saves `railtorail_subplots_hints.(png\|pdf)` instead of `railtorail_subplots_4x2.*`. | plot cell |
| `tools/compare_hints.py`: baseline vs hints (success, iterations to success, goals met; CSV + plot). | new file |
