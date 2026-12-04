# What the paper / repo report (what to compare against)

Source: C. Liu and D. Chitnis, "EEsizer: LLM-based AI agent for sizing of analog and mixed signal circuit",
IEEE TCAS-I, Dec 2025 (preprint arXiv:2509.25510). All original tests were done in **August 2025** with models
that are now retired, so **exact numbers cannot be reproduced**: the LLM is stochastic and the models differ.
What you *can* reproduce exactly is the simulation/measurement part (initial rows), and you can compare the
*behaviour* (success rate, iterations, trends) with today's models.

## 1. Initial-circuit numbers (deterministic: must match exactly)

| Setting | Gain* (dB) | UGBW (MHz) | PM (°) | Power (mW) | CMRR (dB) | THD (dB) | Offset (mV) | Swing (V) | ICMR (V) |
|---|---|---|---|---|---|---|---|---|---|
| 90 nm opamp, CL=10p, RL=1k (Table VI 90 nm / Table VII G1, G3 "Initial") | 33.23 | 0.50 | 86.55 | 0.68 | 55.93 | -28.35 | 176 | 0.21 | 0.31 |
| **Reproduced on the box (ngspice 44.2, patched notebook)** | 33.23 (AC gain 36.00) | 0.501 | 86.56 | 0.684 | 55.93 | -28.35 | 176.3 | 0.206 | 0.308 |
| 90 nm, CL=50p, RL=100k (Table VII G2 "Initial") | 40.03 | 1 | 75.05 | 0.56 | 46.61 | -37.91 | 2.05 | 1.08 | 1.19 |
| 180 nm (Table VI) | 31.17 | 0.32 | 85.52 | 0.53 | 95.60 | -27.06 | 587 | 0.13 | 0.03 |
| 130 nm (Table VI) | 33.76 | 10.00 | 48.09 | 1.72 | 80.69 | -49.59 | 235 | 0.38 | 0.43 |

\* The "Gain" column of the tables equals the code's **transient gain** (`tran_gain`); the AC gain is printed separately.
Power is computed by the code as I(VDD) x 1.8 V even for the 1.2 V 90 nm circuit (`stat_power(..., vdd=1.8)`);
the paper's numbers include this, so keep it for comparison.

## 2. Fig. 8 / Table IV - eight LLMs on six small circuits (PTM 180 nm, W=1 µm, L=180 nm, max 20 iterations, 10 attempts)

Targets: R-load amp gain ≥20 dB, BW ≥1 MHz, PM ≥60°; 5T-OTA gain ≥40 dB, BW ≥1 MHz, PM ≥60°;
ring oscillator 10 GHz; INV delay 10 ps, NAND 20 ps, XOR 30 ps, transient power 5 pW.

Findings: **o3 100 % success on all circuits** with the fewest iterations (more on the oscillator);
Claude 3.5 Sonnet 100 % but many iterations on the OTA; GPT-4.1 similar except 40 % on the oscillator;
Gemini 2.0 Flash weaker on XOR; Claude 3 Sonnet and GPT-4o-mini lower success on NAND/XOR; Claude 3 Haiku failed oscillator and OTA.

Repo coverage: only the OTA (`agent_4o`, `agent_4omini`) and amplifier notebooks are published. **The digital/oscillator
metric code (delay, frequency, transient power) and the R-load notebook are not in the repo**, so the full Fig. 8 cannot be
re-run from this code.

## 3. Fig. 10 / Table V - opamp, Gemini 2.0 Flash vs GPT-4.1 vs o3, 180/130/90 nm, 5 attempts, max 25 iterations

* Success rate falls from 180 nm to 90 nm for all three; **at 90 nm only o3 succeeded**; GPT-4.1 OK at 180/130, failed at 90.
* Table V (time): o3 avg 22 iterations, 73 min total (3 m 16 s per iteration); GPT-4.1 25 iterations, 61 min;
  Gemini 2.0 25 iterations, 39 min. Simulation time ~4 s per iteration (negligible).

## 4. Table VI - Gemini 2.0 Flash, opamp at three nodes (targets: gain ≥65 dB, UGBW ≥10 MHz, PM ≥50°, power ≤10 mW, CMRR ≥100 dB, THD ≤-26 dB, offset ≤1 mV, swing and ICMR = rail-to-rail)

* 180 nm: 2 of 5 attempts succeeded (13 and 15 iterations).
* 130 nm: 1 of 5 (22 iterations).
* 90 nm: 0 of 5.
Typical failures: rail-to-rail swing / ICMR, THD and phase margin.

Note: the published notebooks are configured for **90 nm / 1.2 V**. Running 180 nm or 130 nm needs a different netlist
(`.include 'ptm_180.txt'`, VDD 1.8 V, L=180n, Vcm 0.9) **and** editing hard-coded 1.2 V / 0.6 V sweep limits inside the
metric functions (`dc Vcm 0 1.2`, `Vin2 ... 0.6`, `stop_vcm = 1.25`, `input==0.6`). I did not change these.

## 5. Table VII / Fig. 11 - o3, 90 nm, three spec groups, 5 attempts each, max 25 iterations

| Group | Load | Key targets | Result |
|---|---|---|---|
| G1 | CL 10 pF, RL 1 kΩ | UGBW ≥10 MHz, PM ≥50°, P ≤10 mW, CMRR ≥100 dB | 2/5 succeeded (16 and 20 iterations); G1-2: gain 69.14 dB, UGBW 19.95 MHz, PM 77.01°, 6.11 mW, CMRR 112 dB, THD -36.82 dB, offset 0.02 mV, swing 1.16 V, ICMR 1.19 V |
| G2 | CL 50 pF, RL 100 kΩ | UGBW ≥5 MHz, PM ≥45°, P ≤5 mW | 1/5 (20 iterations) |
| G3 | CL 10 pF, RL 1 kΩ | UGBW ≥50 MHz, PM ≥50°, P ≤20 mW, CMRR ≥80 dB | 1/5 (16 iterations) |

Fig. 11 (= `figures/rail-to-rail-process.png`) shows the per-iteration traces of the 5 G1 attempts; the notebook's last cell
draws the same kind of plot from `output/90nm/g2_o3.csv`.

## 6. Figs. 12-14 - variation test

Design G1-2 with a hand-designed bias circuit; transistor sizes varied with σ = 5 nm, Vth with σ = 10 mV.
10 samples (Fig. 13): DC and transient behaviour stable. 50 samples (Fig. 14): ICMR and swing always pass,
**gain and UGBW pass rates 78 % and 76 %**.

Repo coverage: `variation/monte carlo.ipynb` only *generates* perturbed netlists (and referred to a missing
`a7_current_mc.cir`); the bias circuit and the measurement code for Figs. 13/14 are not published. The patched notebook
uses `a5.cir` (the README's 180 nm example result) and an added cell simulates the 50 samples and plots gain / UGBW / PM
histograms. Treat this as an approximation of the paper's figure, not a reproduction.

## 7. README example (Gemini 2.0 Flash-Lite, complementary class-AB opamp, 180 nm)

Specs: swing >1.7 V, offset <1 mV, ICMR >1.6 V, gain >60 dB, UGBW >10 MHz, PM >50°, power <50 mW, CMRR >100 dB, THD <-26 dB.
Result netlist `variation/a5.cir`; history `figures/rail-to-rail-process.png`; variation `figures/monte-carlo-10var.png`.
Simulating `a5.cir` on the box gives DC gain 102.6 dB, UGBW 12.6 MHz, PM 60.3°.
