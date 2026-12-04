# Running the patched EEsizer on Windows (step by step)

This folder is the original [eelab-dev/EEsizer](https://github.com/eelab-dev/EEsizer) repository
(commit `3af9421`, April 2026) plus a small compatibility patch (see `PATCHES.md`).
The circuit netlists, prompts, metric functions and optimisation loop are unchanged;
only the retired LLM calls, the hard-coded ngspice path and a few crash bugs were fixed.

Time needed: about 30 minutes for setup, then 30-90 minutes per optimisation attempt (mostly waiting for the LLM).

---

## 0. What you need

| Item | How to check | Notes |
|---|---|---|
| Python 3.10 - 3.13 (64-bit) | `py --version` in PowerShell | Install from python.org; tick "Add python.exe to PATH". |
| VS Code + extensions **Python** and **Jupyter** (Microsoft) | Extensions tab | |
| ngspice for Windows, 64-bit | `C:\Spice64\bin\ngspice_con.exe -v` | See step 1. |
| An LLM API key (or the free `mock` mode to test) | | See step 5. |

## 1. ngspice: use the *console* build

The notebooks run ngspice in batch mode (`ngspice -b file.cir`) and read its text output.
On Windows that only works with **`ngspice_con.exe`** (console build). `ngspice.exe` is the GUI build:
it opens a window and the notebook gets no output.

1. If you have not got it yet: download `ngspice-47_64.7z` from
   <https://sourceforge.net/projects/ngspice/files/ng-spice-rework/47/> and extract it to `C:\`
   (7-Zip). You get `C:\Spice64\bin\ngspice_con.exe`.
   If you already installed ngspice somewhere else, find `ngspice_con.exe` in its `bin` folder.
2. Test in PowerShell: `C:\Spice64\bin\ngspice_con.exe -v` should print the version.
3. You will put this path in `.env` as `NGSPICE_PATH` (step 5). If it is `C:\Spice64\bin\ngspice_con.exe`
   it is found automatically.

> The authors used ngspice 44.2 (the version on my Linux test box, which reproduced their numbers exactly).
> ngspice 47 should give the same or nearly the same numbers; tiny differences in the last digits are normal.

## 2. Unzip and open

1. Unzip `EEsizer-patched.zip` to a short path **outside OneDrive**, e.g. `C:\work\EEsizer-patched`.
2. VS Code -> *File -> Open Folder...* -> select `C:\work\EEsizer-patched`.
3. Open a terminal in VS Code (*Terminal -> New Terminal*, PowerShell).

## 3. Create a virtual environment and install packages

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
# if you get "running scripts is disabled": run once
#   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
# and activate again
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## 4. Turn on UTF-8 mode for Python (once)

LLMs sometimes write characters such as `µ` into netlists; Windows' default encoding cannot save them.

```powershell
setx PYTHONUTF8 1
```

Close **and reopen** VS Code afterwards (the setting is read at start-up).

## 5. Configure the LLM (the single config file `.env`)

```powershell
copy .env.example .env
code .env
```

Pick ONE of these (details in the comments inside `.env`):

| Option | `.env` lines | Cost | Comment |
|---|---|---|---|
| **Google Gemini (free tier)** | `LLM_PROVIDER=gemini`<br>`GEMINI_API_KEY=...` (from <https://aistudio.google.com/apikey>) | free (rate-limited) | Closest to the paper's Gemini 2.0 Flash runs. Default model `gemini-3.6-flash`; also try `gemini-4-hydrogen`. Keep `LLM_SLEEP_SCALE=1`. |
| **OpenAI, cheap** | `LLM_PROVIDER=openai`<br>`OPENAI_API_KEY=sk-...`<br>`LLM_MODEL=gpt-6-luna` | roughly $0.1-0.3 per attempt (estimate) | Official replacement for gpt-4o / gpt-4o-mini / gpt-4.1. |
| **OpenAI, closest to the paper's best (o3)** | `LLM_MODEL=gpt-6.1-sol` | roughly $2-5 per attempt (estimate) | Official replacement for o3 (o3 shuts down 11 Dec 2026). |
| Anthropic (Claude) | `LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY=...` | paid | default `claude-sonnet-5-5` (replacement for the paper's Claude 3.5 Sonnet); uses Anthropic's OpenAI-compatible endpoint |
| Groq | `LLM_PROVIDER=groq`, `GROQ_API_KEY=...` | free tier | default `openai/gpt-oss-120b` |
| OpenRouter | `LLM_PROVIDER=openrouter`, `OPENROUTER_API_KEY=...`, `LLM_MODEL=<id>` | free `:free` models exist | |
| Local Ollama | `LLM_PROVIDER=ollama`, `LLM_MODEL=qwen3` | free, needs a strong PC | |
| **Dry run** | `LLM_PROVIDER=mock` | free | Fake LLM, tests ngspice + the pipeline only. |

Also set `NGSPICE_PATH=C:\Spice64\bin\ngspice_con.exe` if yours is elsewhere.

Leave `LLM_TEMPERATURE` empty: current reasoning models (GPT-6.x, o-series) reject it.
If a provider rejects any optional parameter, the code removes it and retries automatically.

## 6. Check the setup

```powershell
python tools\check_setup.py          # packages + ngspice (runs a tiny RC filter)
python tools\check_setup.py --llm    # also sends 2 tiny requests to your LLM
```

Both should end with `ALL GOOD`.

## 7. Dry run of the whole pipeline (no API cost)

```powershell
$env:LLM_PROVIDER="mock"; python tools\run_notebook.py agent_test_gpt\agent_gpt_openai.ipynb --iters 2; Remove-Item Env:LLM_PROVIDER
```

Expected: `OK`, and `agent_test_gpt\output\90nm\g2_o3.csv` whose **iteration 0** row is

```
0,35.9955...,33.2291...,0.20621...,0.17631...,0.308,501185.97...,86.5574...,0.00068415...,55.9335...,-28.3535...
```

These are exactly the "G1 Initial" numbers of the paper's Table VII (gain 33.23 dB, UGBW 0.50 MHz, PM 86.55,
power 0.68 mW, CMRR 55.93 dB, THD -28.35 dB, offset 176 mV, swing 0.21 V, ICMR 0.31 V) and exactly what the
authors' own notebook printed. If you get them, ngspice and all metric code work on your PC.
(The mock "optimiser" only scales widths by 15 %; it is not supposed to meet the specs.)
Delete `agent_test_gpt\output` afterwards so the real run starts with a clean CSV.

## 8. Real runs

You can either open a notebook in VS Code, pick the kernel `.venv` (top right), and press **Run All**,
or run it headless (output is saved as `<name>.executed.ipynb`, useful for long runs):

```powershell
python tools\run_notebook.py agent_test_gpt\agent_gpt_openai.ipynb
python tools\run_notebook.py agent_test_gpt\agent_gpt_openai.ipynb --runs 5     # 5 attempts like the paper
```

VS Code must run notebooks **in the notebook's own folder** (the default: setting `jupyter.notebookFileRoot` = `${fileDirname}`),
because all paths (`ptm_90.txt`, `output/...`) are relative.

### Which notebook gives which result

| Notebook (folder) | Circuit / setting | Paper result to compare | Output files |
|---|---|---|---|
| `agent_test_gpt/agent_gpt_openai.ipynb` (**main one**) | 20-transistor rail-to-rail opamp (complementary input, class-AB output), PTM 90 nm, 1.2 V, CL=10 pF, RL=1 kΩ, 10 specs | Table VII (o3, 90 nm, groups G1-G3), Fig. 11 | `output/90nm/g2_o3.csv` (one row per iteration, each attempt starts at iteration 0), `output/90nm/result_history.txt`, final netlist copied to `output/90nm/netlist_cs_o3/a1.cir`, plot `railtorail_subplots_4x2_g1.pdf` |
| `agent_test_gemini/gemini_2.0.ipynb` | same opamp and specs (identical code, Gemini-style prompts) | Table VI / Fig. 10 (Gemini 2.0 Flash), README example | `output/90nm/g2_o3.csv`, `output/netlist_g13/a3.cir`, `railtorail_subplots_4x2.pdf` |
| `agent_test_gpt/agent_4o.ipynb`, `agent_4omini.ipynb` | 7-transistor OTA with buffer, built-in BSIM4 model, gain/BW/PM | Fig. 8 "5T-OTA" bars (older version of the agent) | `ota_results_history_4o.csv` / `_mini.csv`, `ota_gain.pdf`, `ota_pm.pdf`, `ota_bw.pdf` |
| `agent_test_claude/agent_claude3.5.ipynb` | opamp, 180 nm, LangChain version (older code) | Claude 3.5 Sonnet runs | `g13.csv`, `g13/a9.cir`, `railtorail_*.pdf` |
| `variation/monte carlo.ipynb` | variation samples of the optimised `a5.cir` (180 nm) | Fig. 13/14 (only approximately, see `RESULTS_TO_COMPARE.md`) | `var1..50.cir`, `variation_histograms.png` |

### Choosing the specification group (paper Table VII)

The specs are the sentence `tasks_generation_question` in the "User Input" cell. The notebook as published
mixes groups, so for a clean comparison paste one of these:

* **G1** (CL=10p, RL=1k, keep netlist as is):
  `This is a circuit netlist, optimize this circuit with a output swing above 1.2V, input offset smaller than 0.001V, input common mode range bigger than 1.2, ac gain and transient gain above 65dB, unity bandwidth above 10000000Hz, phase margin bigger than 50 degree, power smaller than 0.01W, cmrr bigger than 100dB and thd small than -26dB`
* **G2** (also change the netlist lines to `Cl out 0 50p` and `Rl out 0 100k`):
  `... unity bandwidth above 5000000Hz, phase margin bigger than 45 degree, power smaller than 0.005W, cmrr bigger than 100dB ...` (rest as G1)
* **G3** (CL=10p, RL=1k):
  `... unity bandwidth above 50000000Hz, phase margin bigger than 50 degree, power smaller than 0.02W, cmrr bigger than 80dB ...` (rest as G1)

Keep the exact wording style ("above", "smaller than", "bigger than"): the target extraction depends on the LLM understanding it.

### Useful `.env` knobs for long runs

* `EESIZER_MAX_ITER=25` iterations per attempt (paper: 25 for the opamp, 20 for small circuits).
* `EESIZER_NUM_RUNS=5` attempts in one go (paper: 5 per node/group).
* `LLM_SLEEP_SCALE=1` keeps the original 50 s of pauses per iteration (needed on free tiers); `0` on paid tiers makes it much faster.

## 9. Troubleshooting

| Symptom | Fix |
|---|---|
| `ngspice executable not found` / empty `.dat` files / a ngspice window pops up | Set `NGSPICE_PATH` to `...\bin\ngspice_con.exe` (console build). |
| `UnicodeEncodeError: 'charmap' codec` | Step 4 (`setx PYTHONUTF8 1`, restart VS Code). |
| `429` / `RESOURCE_EXHAUSTED` / rate limit | Free tier limit: keep `LLM_SLEEP_SCALE=1` or higher (e.g. 2), or use a paid key. The client retries 6 times automatically (`LLM_MAX_RETRIES`). |
| `404 model not found` | Model name typo or retired model; check the provider's model list and set `LLM_MODEL`. |
| `Could not parse JSON from LLM output` | The model ignored the "return JSON only" instruction. Re-run the cell; or use a stronger model. |
| `KeyError` / `TypeError ... NoneType` inside `optimization()` | The model did not request one of the analyses that has a target (original code requires it). Re-run from the "function calling" cell, or set `LLM_TOOL_MODEL` to a stronger model. |
| Plot shows several attempts mixed | The CSV is *appended* on purpose (one batch per attempt). Delete `output\90nm\g2_o3.csv` to start fresh. |
| Every iteration says `vgs - vth ... < 0` | Normal at the start: the initial design has transistors in sub-threshold; the agent is supposed to fix the biasing. |
