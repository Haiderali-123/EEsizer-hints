# EEsizer-hints

A course-project copy of **EEsizer**, with a 2026 compatibility layer, robustness patches, and one novelty: **sensitivity-guided prompting** (a measured hint table injected into the LLM resize prompts).

This is **not** the official EEsizer repository. Do not confuse it with the upstream project.

## Credit and license

The original EEsizer design, notebooks, netlists, and results are by Chang Liu and Danial Chitnis (EElab.dev):

- Original repository: <https://github.com/eelab-dev/EEsizer>
- Paper: Chang Liu and Danial Chitnis, "EEsizer: Llm-based ai agent for sizing of analog and mixed signal circuit," *IEEE Transactions on Circuits and Systems I: Regular Papers*, Dec 2025. [IEEE Xplore](https://ieeexplore.ieee.org/abstract/document/11318860), [arXiv preprint](https://arxiv.org/pdf/2509.25510).

This copy keeps the original [MIT License](LICENSE) and copyright notice (`Copyright (c) 2025 EElab.dev`).

The patches, Gemini compatibility layer, and hint-table novelty in this repository were added for an MS EE course reproduction (NUST, CS877).

## What was patched

The LLMs named in the original notebooks are retired. Every LLM call now goes through [`eesizer_compat.py`](eesizer_compat.py), configured by a single `.env` file (OpenAI, Gemini, Groq, OpenRouter, Anthropic, Ollama, a custom OpenAI-compatible endpoint, or an offline `mock` provider).

Robustness patches (see [`PATCHES.md`](PATCHES.md) and the scripts in [`tools/`](tools/)):

- more reliable ngspice `.end` handling
- a complete tool plan is forced when the model returns a partial one
- metric values are reset and stale `.dat` files are deleted between measurements, so a failed sim cannot reuse the previous iteration's numbers

Windows setup, including the ngspice path, is documented in [`RUN_ON_WINDOWS.md`](RUN_ON_WINDOWS.md). Paper numbers to compare against are in [`RESULTS_TO_COMPARE.md`](RESULTS_TO_COMPARE.md).

The baseline Gemini notebook is still [`agent_test_gemini/gemini_2.0.ipynb`](agent_test_gemini/gemini_2.0.ipynb). The novelty lives in a separate notebook so the baseline stays untouched.

## CS877 Deliverable 3: Reproducing All Report Tables and Figures

All raw 5-vs-5 experimental logs (`gemini-3.1-flash-lite`, `ngspice 47`, 5 attempts x 25 iterations per method on the 90 nm 20-transistor rail-to-rail op-amp) are archived in [`results/d3_raw/`](results/d3_raw/):

- `results/d3_raw/g2_o3.csv` — 5 baseline attempts (`Baseline (No Hints)`, 130 rows)
- `results/d3_raw/g2_o3_hints.csv` — 5 sensitivity-guided attempts (`Sensitivity-Guided (Ours)`, 130 rows)
- `results/d3_raw/hint_log.txt` — per-iteration measured $+5\%$ sensitivity tables and top levers across all 5 hint attempts
- `results/d3_raw/result_history.txt` — logged iteration history
- `results/d3_raw/hints_last_sizing_prompt.txt` — last full sizing prompt with injected sensitivity table

### Regenerate every table and figure in `CS877_581314_HaiderAli.pdf`

From the repository root (requires `numpy`, `pandas`, `scipy`, `matplotlib`):

```bash
python tools/generate_d3_artifacts.py --raw-dir results/d3_raw --out-dir results/d3_generated
```

This single deterministic command regenerates all CSV/JSON summaries, LaTeX tables, and publication-grade figures (300 dpi PNG + vector PDF) used in the report:

| Report Item | Generated File(s) in `results/d3_generated/` |
|---|---|
| **Table I** (Main 5-vs-5 results, mean ± SD, stats, cost) | `table1_main_results.tex`, `attempts_tol05.csv`, `attempts_tol00.csv`, `d3_summary_metrics.json` |
| **Table II** (2024–2025 literature comparison) | `table2_lit_comparison.tex` |
| **Table III** (Tolerance sensitivity sweep 0%–10%) | `table4_tol_sweep.tex`, `tolerance_sweep.csv` |
| **Table IV** (Per-specification pass rates at 5% tol.) | `table3_per_spec.tex`, `per_spec_tol05.csv` |
| **Fig. 1** (Best-so-far goals vs. iteration, 5% & 0% tol.) | `fig1_goals_vs_iter.pdf`, `fig1_goals_vs_iter.png` |
| **Fig. 2** (Tolerance sensitivity sweep 0%–10%) | `fig2_tolerance_sweep.pdf`, `fig2_tolerance_sweep.png` |
| **Fig. 3** (Per-spec pass rates & CMRR trajectories) | `fig3_per_spec_error.pdf`, `fig3_per_spec_error.png` |
| **Fig. 4** (Hint-table ngspice cost & failure cases) | `fig4_cost_and_failures.pdf`, `fig4_cost_and_failures.png` |

---

## Novelty: sensitivity-guided hint table

The original loop asks the LLM to resize transistors from previous netlists and measured metrics only. This add-on, in [`agent_test_gemini/gemini_hint.ipynb`](agent_test_gemini/gemini_hint.ipynb), gives the model a **measured sensitivity table** before each resize:

1. The current netlist is re-simulated unchanged, then once for each matched transistor group with that group's **W made 5% larger** (pairs such as M1+M2 move together so the circuit stays symmetric). Default: 8 groups.
2. The loop's own metric functions (gain, power, swing, offset, ICMR, CMRR) plus interpolated UGBW / phase margin are recorded. The change versus the unperturbed netlist is the sensitivity.
3. A short block is added to the sizing prompts: current values, targets, which goals are still failing, the table, and the **two best transistors to adjust** for each failing goal.
4. **No extra LLM calls** (still three per iteration). The only added cost is extra ngspice runs on your machine — about **22 seconds per iteration** on the Linux test box with ngspice (about 9 minutes per 25-iteration attempt, or about 45 minutes for five attempts). Your PC may be faster or slower.

THD is left out of the table by default (one THD measurement is slow). It is still measured and checked in the normal loop. Extra simulations use a scratch folder, so they do not overwrite the loop's `output/*.dat` files. If a row or the whole table fails, the loop continues without it.

Implementation details, optional variables, and caveats are in [`HINTS_README.md`](HINTS_README.md). The added cell source is [`tools/hints_cell.py`](tools/hints_cell.py); [`tools/patch_hints.py`](tools/patch_hints.py) rebuilds the notebook from `gemini_2.0.ipynb`.

## How to run on Windows (VS Code)

1. Clone this repository and open the project folder in VS Code.
2. Create a Python 3.13 virtual environment, then install dependencies:

   ```bat
   pip install -r requirements.txt
   ```

3. Copy [`.env.example`](.env.example) to `.env` in the project root. Fill in your API key (placeholders only in the example — never commit `.env`). Set the ngspice **console** binary, for example:

   ```
   LLM_PROVIDER=gemini
   LLM_MODEL=gemini-3.1-flash-lite
   GEMINI_API_KEY=your_key_here
   NGSPICE_PATH=C:\Spice64\bin\ngspice_con.exe
   EESIZER_HINTS=1
   EESIZER_NUM_RUNS=5
   EESIZER_MAX_ITER=25
   LLM_SLEEP_SCALE=1
   ```

   Keep the same model, targets, `EESIZER_NUM_RUNS`, `EESIZER_MAX_ITER`, and `LLM_SLEEP_SCALE` as your baseline runs if you want a fair comparison.

4. Open `agent_test_gemini\gemini_hint.ipynb`, select the venv kernel, **Restart**, then **Run All**. Run only one notebook at a time (shared `output/` folder; ngspice may hang otherwise).
5. Results:

   - `agent_test_gemini\output\90nm\g2_o3_hints.csv`
   - plot `agent_test_gemini\railtorail_subplots_hints.png`
   - tables the model saw: `agent_test_gemini\output\90nm\hint_log.txt`

The baseline notebook `gemini_2.0.ipynb` still writes `g2_o3.csv`. You do not need to rerun it if you already have that file.

## Compare baseline vs hints

From the project root, in the VS Code terminal with your venv:

```bat
python tools\compare_hints.py --baseline agent_test_gemini\output\90nm\g2_o3.csv --hints agent_test_gemini\output\90nm\g2_o3_hints.csv --out agent_test_gemini
```

It prints success rate, iterations to success, and goals met for each attempt, and writes `hints_compare_attempts.csv`, `hints_compare_summary.csv`, and `hints_compare.png`.

- `--tol 0.05` judges with the loop's 5% tolerance instead of the strict repo targets.
- `--max-attempts 5` uses only the first five attempts of each file.

`EESIZER_HINTS=0` in `gemini_hint.ipynb` runs the plain loop and writes `g2_o3_nohints.csv`, never `g2_o3.csv`.

## Original EEsizer README

The text below is the upstream README, kept for attribution. The "Getting Started" API-key snippet there is outdated; use `.env` as described above, and [`RUN_ON_WINDOWS.md`](RUN_ON_WINDOWS.md).

# EEsizer: LLM-based AI Agent for Sizing of Analog and Mixed Signal Circuit

## Introduction

This project introduces an LLM-based AI agent designed to assist with sizing in analog and mixed-signal (AMS) circuit design. By integrating large language models (LLMs) with Ngspice simulation, custom data analysis functions, and employing prompt engineering strategies, the agent effectively optimizes circuits to meet specified performance metrics.
The tool takes as input a SPICE-based netlist and natural language performance specifications, and outputs both an iterative optimization process and the final optimized netlist. You can visualize and track the optimization history and verify the robustness of the final design using the provided variation test. Multiple LLMs are supported and can be selected by the user.

## Key Features

1. AI-assisted sizing: Get LLM-generated suggestions for transistor dimensions based on input specifications
2. SPICE-compatible output: Generates netlists compatible with popular circuit simulators ngspice.
3. Simulation in-loop: Achieved by LLM function calling. All the functions are pre-defined in the agent.
4. Performance-aware iterative optimization: Considers the required key AMS metrics during sizing. Result history is also used to provide a highly relevant context to enable effective in-context learning.

## Getting Started

### Available Metrics
| Metric            | Description                          | Target Example        | Units  |
|-------------------|--------------------------------------|-----------------------|--------|
| `ac_gain`         | Small-signal voltage gain            | `>60`                 | dB     |
| `tran_gain`       | Large-signal transient gain          | `>55`                 | dB     |
| `phase_margin`    | Stability margin                     | `>60`                 | °      |
| `power`           | Total power consumption              | `<0.002`                  | W     |
| `THD`             | Total harmonic distortion            | `<-26`                  | dB      |
| `CMRR`            | Common-mode rejection ratio          | `>80`                 | dB     |
| `output_swing`    | Maximum output voltage range         | `>1.5`                | V      |
| `offset`          | Input-referred offset voltage        | `<0.005`                  | V     |
| `ICMR`            | Input common-mode range              | `>1.5`                | V      |
| `bandwidth`       | -3dB bandwidth                       | `>10000`                | Hz    |
| `unity_bandwidth` | Unity-gain bandwidth                 | `>20000`                | Hz    |

### Available Circuits(please find in [netlist](/initial_circuit_netlist))
| Circuit                       | Description                                               | Number of Transistors |
|-------------------------------|-----------------------------------------------------------|-----------------------|
| `R_load.cir`                  | Basic amplifier with resistor load                        | `1`                   |
| `diode_load.cir`              | Basic amplifier with diode connected load                 | `2`                   |
| `inverter.cir`                | Inverter                                                  | `2`                   |
| `nand.cir`                    | Nand gate                                                 | `4`                   |
| `osc3.cir`                    | 3 Stages Ring Oscillator                                  | `6`                   |
| `ota.cir`                     | 5 transistor OTA with buffer output                       | `7`                   |
| `telescope_cascode.cir`       | Telescope cascode amplifier                               | `9`                   |
| `xor.cir`                     | XOR gate                                                  | `12`                  |
| `complementary_classAB_opamp.cir` | Complementary input stage and class AB output stage opamp | `20`                  |


### Basic Usage 
1. Choose a LLM model from [Claude 3 family](/agent_test_claude/agent_claude3.5.ipynb), [GPT 4o](/agent_test_gpt/agent_4o.ipynb) and [4o mini](/agent_test_gpt/agent_4omini.ipynb), and [gemini 2.0](/agent_test_gemini/gemini_2.0.ipynb) are available in the corresponding folder. 
Please add your api key and url in .env use the format below:
```
API_URL="your url"
API_KEY=your api
```
2. Find a netlist in [available netlist](/initial_circuit_netlist) or prepare your own circuit netlist (SPICE format) and load it to netlist input:
```
with open('../initial_circuit_netlist/complementary_classAB_opamp.cir', 'r') as f:
    netlist = f.read() 
```
or copy and paste it to variable 'netlist'.

3. Specify your performance constraints from available metrics and input to 'User input' block and input to variable:
```
tasks_generation_question = "This is a circuit netlist, optimize this circuit with ... "
```
4. Run the LLM-sizing tool and get the results.
5. Further verify the circuit by a variation test in [variation](/variation)

## Example 

**Model**: [Gemini 2.0 lite](/agent_test_gemini/gemini_2.0.ipynb)

**User input**:    
```

tasks_generation_question = "This is a circuit netlist, optimize this circuit with a output swing above 1.7V, input offset smaller than 0.001V, input common mode range bigger than 1.6, ac gain and transient gain above 60dB, unity bandwidth above 10000000Hz, phase margin bigger than 50 degree, power smaller than 0.05W, cmrr bigger than 100dB and thd small than -26dB"

```

**Netlist**: [Complemention classAB opamp](/initial_circuit_netlist/complementary_classAB_opamp.cir)

### Model Output:

**Output netlist**: [Optimized netlist](/variation/a5.cir)

**Result history**:

![Optimization results for the opamp.](/figures/rail-to-rail-process.png)

### Variation Results:

![Variation results.](/figures/monte-carlo-10var.png) 

## Evaluation of LLMs

We evaluated the performance of different LLMs to assess their applicability and optimization effectiveness across seven basic circuits. 

![Performance comparison of different LLMs](/figures/performance-new.png) 

# Publication

This work is published in [IEEE TCAS I](https://ieeexplore.ieee.org/abstract/document/11318860), and the preprint is available on [Arxiv](https://arxiv.org/pdf/2509.25510). Please cite below for reference: 

_Chang Liu and Danial Chitnis, "EEsizer: Llm-based ai agent for sizing of analog and mixed signal circuit." IEEE Transactions on Circuits and Systems I: Regular Papers, Dec 2025._

# Acknowledgements 

This work was made possible by Peter Denyer's PhD Scholarship at The University of Edinburgh.
