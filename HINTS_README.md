# Novelty: sensitivity-guided prompting ("hint table")

## What it does
The original EEsizer loop asks the LLM to resize transistors *blindly*: it only sees the previous netlists and their
measured metrics, and has to guess which transistor moves which metric.
This add-on gives the LLM a **measured sensitivity table** at every iteration:

1. Before each LLM resize, the **current** netlist is simulated again with ngspice, once unchanged and once for each
   transistor group with its **W made +5 % larger** (matched pairs such as M1+M2 are changed together so the circuit
   stays symmetric). Optionally also L (+5 %).
2. For every run the loop's own metric functions are used (gain, power, swing, offset, ICMR, CMRR) plus an
   interpolated UGBW / phase margin (the notebook's AC sweep has 10 points per decade, i.e. +-26 % steps, too coarse to
   see a 5 % change). The change versus the unperturbed netlist is the sensitivity.
3. A short text block is added to the *optimising* and *sizing* prompts: current values, targets, which goals fail,
   the table (rows = device groups, columns = change of each metric per +5 % W) and the 2 most effective levers for each
   failing metric.
4. **No extra LLM calls** (still 3 per iteration), no extra tokens beyond about 600-700 per prompt; only extra ngspice runs
   on your PC. Free-tier request limits are therefore unaffected.

All extra simulations run in their own scratch folder `agent_test_gemini/output/hints_scratch/`, so the normal
`output/*.dat` / `*.cir` files of the loop are never touched. If a perturbed simulation fails, that row is skipped;
if the whole table fails, the loop continues without it (a message is printed).

THD is **not** in the table (one THD measurement takes about 14 s; set `EESIZER_HINT_THD=1` if you want it anyway).
It is still measured and compared in the normal loop.

## Files
| File | Where it goes in your project | What |
|---|---|---|
| `agent_test_gemini/gemini_hint.ipynb` | `agent_test_gemini\` | the notebook (copy of `gemini_2.0.ipynb` + the novelty; baseline untouched) |
| `tools/hints_cell.py` | `tools\` | source of the added notebook cell (readable code) |
| `tools/patch_hints.py` | `tools\` | script that generated the notebook from `gemini_2.0.ipynb` (reproducible, lists every change) |
| `tools/compare_hints.py` | `tools\` | compares baseline CSV and hints CSV (table + plot) |
| `HINTS_README.md`, `PATCHES.md` | project root | docs (PATCHES.md has a new section at the end) |

`eesizer_compat.py` and the baseline notebook are unchanged.

## Run it (VS Code on Windows)
1. Unzip `hints_novelty.zip` into the project folder (`D:\EEsizer-patched\EEsizer-patched`), accept "merge/replace"
   (only `PATCHES.md` is replaced; everything else is new).
2. `.env` as before (Gemini, `gemini-3.1-flash-lite`, `NGSPICE_PATH=...ngspice_con.exe`). Optional lines for this run:
   ```
   EESIZER_HINTS=1
   EESIZER_NUM_RUNS=5
   EESIZER_MAX_ITER=25
   LLM_SLEEP_SCALE=...        # keep whatever you used for the baseline runs, for a fair comparison
   ```
3. Open `agent_test_gemini\gemini_hint.ipynb`, select the same Python 3.13 kernel, **Restart** and **Run All**
   (same as the baseline notebook; the new cell "Novelty: sensitivity-guided prompting" just defines functions).
   You will see `[novelty hints] hint table ENABLED -> output/90nm/g2_o3_hints.csv` and, every iteration, the table and
   `[novelty hints] 9 circuit evaluations, 8 table rows, ~22 s`.
4. Results: `agent_test_gemini\output\90nm\g2_o3_hints.csv` (same columns as `g2_o3.csv` plus `hints`, `hint_sims`,
   `hint_time_s`), the plot `agent_test_gemini\railtorail_subplots_hints.png`, the tables the LLM saw
   `output\90nm\hint_log.txt`, and the last full sizing prompt `output\90nm\hints_last_sizing_prompt.txt`.
5. Compare with the baseline (from the project root, in the VS Code terminal with your venv):
   ```
   python tools\compare_hints.py --baseline agent_test_gemini\output\90nm\g2_o3.csv --hints agent_test_gemini\output\90nm\g2_o3_hints.csv --out agent_test_gemini
   ```
   It prints a per-attempt and a summary table and writes `hints_compare_attempts.csv`, `hints_compare_summary.csv`
   and `hints_compare.png` (goals met vs iteration, best result per attempt, which goals get met).
   Use `--tol 0.05` to judge with the loop's own 5 % tolerance instead of the strict repo targets, `--max-attempts 5`
   to use only the first five attempts of each file.
6. Fair test: same model, same targets, same `EESIZER_NUM_RUNS` / `EESIZER_MAX_ITER` for both, one run at a time.
   `EESIZER_HINTS=0` in this notebook gives the plain loop (written to `g2_o3_nohints.csv`, never to `g2_o3.csv`).
   Your existing 5-attempt `g2_o3.csv` from `gemini_2.0.ipynb` is the baseline - no need to rerun it.

## Settings (environment variables, all optional)
| Variable | Default | Meaning |
|---|---|---|
| `EESIZER_HINTS` | `1` | 1 = hint table on, 0 = off |
| `EESIZER_HINT_PCT` | `5` | size of the nudge in percent |
| `EESIZER_HINT_MAX_GROUPS` | `8` | how many device groups are perturbed. Order of priority: M1+M2 (nmos input pair), M3+M4 (pmos input pair), M5 (nmos tail), M6 (pmos tail), M7+M8 (pmos load), M13+M14 (nmos mirror), M19 (pmos output), M20 (nmos output); then the cascodes M9+M10, M11+M12, M15+M17, M16+M18 (set 12 for all) |
| `EESIZER_HINT_GROUPS` | - | explicit list instead, e.g. `M1+M2,M5,M19` |
| `EESIZER_HINT_L` | `0` | 1 = also perturb L (twice the rows and time) |
| `EESIZER_HINT_THD` | `0` | 1 = also measure THD per row (+14 s per row) |
| `EESIZER_HINT_BUDGET_S` | `600` | stop adding rows after this many seconds per iteration |
| `EESIZER_CSV` | - | override the CSV file name |

## Cost (measured on the Linux test box with ngspice 44.2; your PC may differ)
* One circuit evaluation (1 main ngspice run + swing/offset/ICMR/CMRR runs, no THD) = about 2.4 s.
* Default (8 groups, W only) = 9 evaluations = **about 22 s extra per iteration** (45 small ngspice runs).
  With `EESIZER_HINT_L=1`: 17 evaluations = about 41 s per iteration.
* A normal iteration (without hints) needs about 20 s of ngspice time on the same box (THD alone is 14 s) plus the three
  LLM calls and the sleeps (`LLM_SLEEP_SCALE`), so the table roughly doubles the simulation time but is small compared
  to the LLM waiting time on the free tier. One attempt of 25 iterations: about +9 min; five attempts: about +45 min.
* LLM calls: unchanged (3 per iteration). Prompt size: +about 2.5 k characters in two of the three prompts.

## Caveats
* The table is a local (linear) estimate around the current design; the LLM may still overshoot - the prompt tells it to
  keep steps small and the normal pass/fail loop corrects it.
* The default groups are written for this repo's op-amp (M1...M20). For another topology the code falls back to one row
  per transistor (still capped at 8).
* UGBW / PM in the table are interpolated, so they differ slightly from the loop's grid-based UGBW/PM
  (e.g. 0.61 vs 0.50 MHz for the initial circuit). The loop's own numbers are used everywhere else.
* The power column uses the repo's `stat_power()` (includes its 1.8 V factor), the same as the loop.
* Do not run two notebooks at the same time (shared `output/` folder, ngspice may hang).
* The mock runs used for testing prove the plumbing (table computed with real ngspice, present in the prompt, CSV,
  plots), not that the table improves the LLM. That is what the 5-attempt comparison is for.
