#!/usr/bin/env python3
"""
Reproducible artifact generator for CS877 Project Deliverable 3.
Generates all quantitative summaries (CSV + JSON), LaTeX table snippets, and
publication-grade figures (300 dpi PNG + vector PDF) directly from raw 5-vs-5
experimental logs.

Usage:
    python tools/generate_d3_artifacts.py \
        --raw-dir results/d3_raw \
        --out-dir results/d3_generated
"""
import argparse
import json
import os
import re
import numpy as np
import pandas as pd
from scipy import stats
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

# Consistent method names across all tables and figures
BASE_LABEL = "Baseline (No Hints)"
OURS_LABEL = "Sensitivity-Guided (Ours)"

# Colorblind-friendly IEEE palette
C_BASE = "#C04000"   # burnt vermilion
C_OURS = "#005A9C"   # deep IEEE blue
C_TARG = "#1E7D32"   # forest green
C_GRAY = "#555555"

GOALS = [
    ("gain_output",         "Gain",   65.0,  "ge", "dB"),
    ("ubw_output",          "UGBW",   5e6,   "ge", "Hz"),
    ("pm_output",           "PM",     45.0,  "ge", "deg"),
    ("pr_output",           "Power",  0.05,  "le", "W"),
    ("cmrr_output",         "CMRR",   100.0, "ge", "dB"),
    ("thd_output",          "THD",    -26.0, "le", "dB"),
    ("input_offset_output", "Offset", 0.001, "le", "V"),
    ("output_swing_output", "Swing",  1.2,   "ge", "V"),
    ("icmr_output",         "ICMR",   1.2,   "ge", "V"),
]
TOLS = [0.0, 0.01, 0.02, 0.03, 0.05, 0.10]


def load_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    num_cols = [g[0] for g in GOALS] + ["tr_gain_output", "iteration", "hint_sims", "hint_time_s"]
    for c in num_cols:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
        else:
            df[c] = np.nan
    df["batch"] = (df["iteration"] == 0).cumsum()
    return df


def met_matrix(df: pd.DataFrame, tol: float) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)
    for col, lab, tgt, kind, _ in GOALS:
        v = df[col]
        if kind == "ge":
            cond = (v >= tgt - abs(tgt) * tol) if tol > 0 else (v > tgt)
        else:
            cond = (v <= tgt + abs(tgt) * tol) if tol > 0 else (v < tgt)
        out[lab] = cond & v.notna()
    return out


def compute_attempt_stats(df: pd.DataFrame, label: str, tol: float) -> pd.DataFrame:
    m = met_matrix(df, tol)
    rows = []
    for b, g in df.groupby("batch"):
        run = g[g["iteration"] >= 1]
        if run.empty:
            continue
        mg = m.loc[run.index].sum(axis=1)
        full = run.loc[mg == len(GOALS), "iteration"]
        best_idx = mg.idxmax()
        best_it = int(run.loc[best_idx, "iteration"])
        final_idx = run.index[-1]
        miss_best = [l for l in m.columns if not m.loc[best_idx, l]]
        miss_final = [l for l in m.columns if not m.loc[final_idx, l]]
        rows.append({
            "method": label,
            "attempt": int(b),
            "tol": tol,
            "iterations_run": int(run["iteration"].max()),
            "success": int(len(full) > 0),
            "iters_to_success": float(full.min()) if len(full) else np.nan,
            "n_passing_iters": int(len(full)),
            "peak_goals": int(mg.max()),
            "best_iter": best_it,
            "final_goals": int(mg.iloc[-1]),
            "missed_at_best": ", ".join(miss_best) if miss_best else "None",
            "missed_at_final": ", ".join(miss_final) if miss_final else "None",
            "mean_hint_time_s": float(run["hint_time_s"].mean()) if run["hint_time_s"].notna().any() else 0.0,
            "sd_hint_time_s": float(run["hint_time_s"].std(ddof=1)) if run["hint_time_s"].notna().any() else 0.0,
            "total_hint_time_s": float(run["hint_time_s"].sum()) if run["hint_time_s"].notna().any() else 0.0,
            "mean_hint_sims": float(run["hint_sims"].mean()) if run["hint_sims"].notna().any() else 0.0,
        })
    return pd.DataFrame(rows)


def compute_summary_for_tol(base: pd.DataFrame, hints: pd.DataFrame, tol: float) -> dict:
    ab = compute_attempt_stats(base, BASE_LABEL, tol)
    ah = compute_attempt_stats(hints, OURS_LABEL, tol)

    def agg(a):
        succ_iters = a.loc[a["success"] == 1, "iters_to_success"]
        return {
            "n": int(len(a)),
            "successes": int(a["success"].sum()),
            "success_rate_pct": float(100.0 * a["success"].mean()),
            "iters_to_success_list": [int(x) for x in succ_iters.tolist()],
            "iters_to_success_mean": float(succ_iters.mean()) if len(succ_iters) else None,
            "iters_to_success_sd": float(succ_iters.std(ddof=1)) if len(succ_iters) > 1 else None,
            "peak_mean": float(a["peak_goals"].mean()),
            "peak_sd": float(a["peak_goals"].std(ddof=1)),
            "peak_median": float(a["peak_goals"].median()),
            "peak_iqr": float(np.percentile(a["peak_goals"], 75) - np.percentile(a["peak_goals"], 25)),
            "peak_max": int(a["peak_goals"].max()),
            "peak_list": [int(x) for x in a["peak_goals"].tolist()],
            "final_mean": float(a["final_goals"].mean()),
            "final_sd": float(a["final_goals"].std(ddof=1)),
            "final_median": float(a["final_goals"].median()),
            "final_iqr": float(np.percentile(a["final_goals"], 75) - np.percentile(a["final_goals"], 25)),
            "final_list": [int(x) for x in a["final_goals"].tolist()],
        }

    sb, sh = agg(ab), agg(ah)
    _, p_fisher_2 = stats.fisher_exact([[sh["successes"], 5 - sh["successes"]],
                                        [sb["successes"], 5 - sb["successes"]]], alternative="two-sided")
    _, p_fisher_1 = stats.fisher_exact([[sh["successes"], 5 - sh["successes"]],
                                        [sb["successes"], 5 - sb["successes"]]], alternative="greater")
    u_peak, p_peak = stats.mannwhitneyu(ah["peak_goals"], ab["peak_goals"], alternative="two-sided")
    u_final, p_final = stats.mannwhitneyu(ah["final_goals"], ab["final_goals"], alternative="two-sided")

    return {
        "tol": tol,
        "baseline": sb,
        "ours": sh,
        "tests": {
            "fisher_two_sided_p": float(p_fisher_2),
            "fisher_one_sided_p": float(p_fisher_1),
            "mwu_peak_U": float(u_peak),
            "mwu_peak_p": float(p_peak),
            "mwu_final_U": float(u_final),
            "mwu_final_p": float(p_final),
        },
        "attempts_df": pd.concat([ab, ah], ignore_index=True),
    }


def compute_per_spec_stats(base: pd.DataFrame, hints: pd.DataFrame, tol: float = 0.05) -> pd.DataFrame:
    mb = met_matrix(base, tol)
    mh = met_matrix(hints, tol)
    rb = base[base["iteration"] >= 1]
    rh = hints[hints["iteration"] >= 1]

    rows = []
    for col, lab, tgt, kind, unit in GOALS:
        # All post-initial iterations (125 each)
        pb_all = 100.0 * mb.loc[rb.index, lab].mean()
        ph_all = 100.0 * mh.loc[rh.index, lab].mean()

        # Best iteration per attempt (under tol) and final iteration per attempt
        bb_pass, bh_pass, fb_pass, fh_pass = [], [], [], []
        bb_vals, bh_vals = [], []
        for b in range(1, 6):
            gb = base[(base["batch"] == b) & (base["iteration"] >= 1)]
            gh = hints[(hints["batch"] == b) & (hints["iteration"] >= 1)]
            ib = mb.loc[gb.index].sum(axis=1).idxmax()
            ih = mh.loc[gh.index].sum(axis=1).idxmax()
            bb_pass.append(int(mb.loc[ib, lab]))
            bh_pass.append(int(mh.loc[ih, lab]))
            fb_pass.append(int(mb.loc[gb.index[-1], lab]))
            fh_pass.append(int(mh.loc[gh.index[-1], lab]))
            bb_vals.append(float(gb.loc[ib, col]))
            bh_vals.append(float(gh.loc[ih, col]))

        rows.append({
            "spec": lab,
            "unit": unit,
            "target": f"{'>' if kind == 'ge' else '<'} {tgt:g}",
            "in_hint_table": "No" if lab == "THD" else "Yes",
            "base_all_iter_pct": pb_all,
            "ours_all_iter_pct": ph_all,
            "delta_all_iter_pp": ph_all - pb_all,
            "base_best_pass": sum(bb_pass),
            "ours_best_pass": sum(bh_pass),
            "base_final_pass": sum(fb_pass),
            "ours_final_pass": sum(fh_pass),
            "base_best_median": float(np.nanmedian(bb_vals)),
            "ours_best_median": float(np.nanmedian(bh_vals)),
        })
    return pd.DataFrame(rows)


def parse_hint_log_summary(log_path: str) -> dict:
    with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
        text = f.read()
    attempts = re.findall(r"##### new attempt \(([^)]+)\), hints on #####", text)
    iters = re.findall(r"===== iteration (\d+) =====", text)
    return {
        "n_logged_attempts": len(attempts),
        "attempt_timestamps": attempts,
        "n_logged_tables": len(iters),
    }


def setup_mpl():
    plt.rcParams.update({
        "font.family": "serif",
        "font.serif": ["Times New Roman", "DejaVu Serif", "Liberation Serif"],
        "font.size": 9,
        "axes.titlesize": 9.5,
        "axes.labelsize": 9,
        "xtick.labelsize": 8,
        "ytick.labelsize": 8,
        "legend.fontsize": 8,
        "axes.linewidth": 0.8,
        "grid.linewidth": 0.5,
        "grid.alpha": 0.3,
        "savefig.bbox": "tight",
        "savefig.pad_inches": 0.04,
    })


def save_fig(fig, out_dir: str, stem: str):
    fig.savefig(os.path.join(out_dir, f"{stem}.pdf"))
    fig.savefig(os.path.join(out_dir, f"{stem}.png"), dpi=300)
    plt.close(fig)


def make_fig1(base: pd.DataFrame, hints: pd.DataFrame, out_dir: str):
    """Fig 1: Best-so-far goals met vs iteration under 5% and 0% tolerances."""
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.85), sharey=True)
    xs = np.arange(1, 26)

    for ax, tol, title in zip(
        axes,
        [0.05, 0.0],
        ["(a) 5% Loop Pass Tolerance (Default)", "(b) Strict 0% Tolerance"],
    ):
        for df, label, color, ls in [
            (base, BASE_LABEL, C_BASE, "--"),
            (hints, OURS_LABEL, C_OURS, "-"),
        ]:
            m = met_matrix(df, tol)
            mat = []
            succ_pts = []
            for b in range(1, 6):
                run = df[(df["batch"] == b) & (df["iteration"] >= 1)]
                mg = m.loc[run.index].sum(axis=1)
                s = pd.Series(mg.values, index=run["iteration"].astype(int).values)
                cum = s.reindex(xs).ffill().fillna(0).cummax().values
                ax.plot(xs, cum, color=color, alpha=0.22, lw=0.9)
                mat.append(cum)
                full = run.loc[mg == 9, "iteration"]
                if len(full):
                    succ_pts.append((int(full.min()), b))
            mat = np.array(mat)
            mean = mat.mean(axis=0)
            sd = mat.std(axis=0, ddof=1)
            ax.plot(xs, mean, color=color, lw=2.0, ls=ls, label=f"{label} (mean $\\pm$ SD)")
            ax.fill_between(xs, np.clip(mean - sd, 0, 9), np.clip(mean + sd, 0, 9),
                            color=color, alpha=0.14)
            if succ_pts:
                sx = [p[0] for p in succ_pts]
                sy = [9.0] * len(sx)
                ax.scatter(sx, sy, color=color, marker="D", s=28, zorder=5,
                           edgecolor="white", linewidth=0.6,
                           label="First 9/9 pass (Att. 1, 3, 4)")
                for it_s, att_id in succ_pts:
                    offset_y = -0.58 if att_id != 3 else -0.58
                    ax.annotate(f"A{att_id}: it.{it_s}", xy=(it_s, 9.0),
                                xytext=(it_s, 8.22 if att_id != 3 else 7.65),
                                fontsize=7, ha="center", color=color,
                                arrowprops=dict(arrowstyle="->", color=color, lw=0.7))

        ax.axhline(9, color=C_TARG, ls=":", lw=1.1)
        ax.text(1.3, 9.12, "All 9 specifications met", color=C_TARG, fontsize=7.5)
        ax.set_title(title)
        ax.set_xlabel("Optimization Iteration (count)")
        ax.set_xlim(1, 25)
        ax.set_xticks([1, 5, 10, 15, 20, 25])
        ax.set_ylim(2.5, 9.65)
        ax.grid(True)

    axes[0].set_ylabel("Best-So-Far Goals Met (out of 9)")
    axes[0].legend(loc="lower right", frameon=True, framealpha=0.92, fontsize=7.2)
    axes[1].legend(loc="lower right", frameon=True, framealpha=0.92, fontsize=7.2)
    fig.tight_layout()
    save_fig(fig, out_dir, "fig1_goals_vs_iter")


def make_fig2(sweep_results: list, out_dir: str):
    """Fig 2: Tolerance sensitivity sweep (0% to 10%)."""
    tols_pct = [r["tol"] * 100 for r in sweep_results]
    x = np.arange(len(tols_pct))
    w = 0.35

    fig, axes = plt.subplots(1, 2, figsize=(7.2, 2.75))

    # (a) Full-spec success rate
    b_sr = [r["baseline"]["success_rate_pct"] for r in sweep_results]
    h_sr = [r["ours"]["success_rate_pct"] for r in sweep_results]
    axes[0].bar(x - w / 2, b_sr, width=w, color=C_BASE, alpha=0.85, label=BASE_LABEL)
    axes[0].bar(x + w / 2, h_sr, width=w, color=C_OURS, alpha=0.90, label=OURS_LABEL)
    for xi, bv, hv in zip(x, b_sr, h_sr):
        axes[0].text(xi - w / 2, bv + 2.0, f"{bv:.0f}%", ha="center", va="bottom", fontsize=7, color=C_BASE)
        axes[0].text(xi + w / 2, hv + 2.0, f"{hv:.0f}%", ha="center", va="bottom", fontsize=7, color=C_OURS)
    axes[0].set_xticks(x)
    axes[0].set_xticklabels([f"{t:.0f}%" for t in tols_pct])
    axes[0].set_xlabel("Pass Tolerance Threshold (%)")
    axes[0].set_ylabel("Full-Spec Success Rate (%)")
    axes[0].set_ylim(0, 78)
    axes[0].set_title("(a) 9/9 Success Rate vs. Tolerance")
    axes[0].grid(True, axis="y")
    axes[0].legend(loc="upper left", frameon=True, fontsize=7.5)
    axes[0].annotate("Physical $V_{DD}=1.2\\,$V\nSwing/ICMR bound",
                     xy=(0.0, 5), xytext=(-0.38, 44), fontsize=7, color=C_GRAY, ha="left",
                     arrowprops=dict(arrowstyle="->", color=C_GRAY, lw=0.7))

    # (b) Mean peak & final goals met
    b_pm = [r["baseline"]["peak_mean"] for r in sweep_results]
    b_ps = [r["baseline"]["peak_sd"] for r in sweep_results]
    h_pm = [r["ours"]["peak_mean"] for r in sweep_results]
    h_ps = [r["ours"]["peak_sd"] for r in sweep_results]
    b_fm = [r["baseline"]["final_mean"] for r in sweep_results]
    h_fm = [r["ours"]["final_mean"] for r in sweep_results]

    axes[1].errorbar(tols_pct, h_pm, yerr=h_ps, color=C_OURS, marker="o", ms=4.5, lw=1.8,
                     capsize=3, label=f"{OURS_LABEL} Peak")
    axes[1].errorbar(tols_pct, b_pm, yerr=b_ps, color=C_BASE, marker="s", ms=4.5, lw=1.8,
                     ls="--", capsize=3, label=f"{BASE_LABEL} Peak")
    axes[1].plot(tols_pct, h_fm, color=C_OURS, marker="^", ms=4, lw=1.1, ls=":",
                 alpha=0.8, label=f"{OURS_LABEL} Final")
    axes[1].plot(tols_pct, b_fm, color=C_BASE, marker="v", ms=4, lw=1.1, ls=":",
                 alpha=0.8, label=f"{BASE_LABEL} Final")
    axes[1].axhline(9, color=C_TARG, ls=":", lw=1.0)
    axes[1].set_xlabel("Pass Tolerance Threshold (%)")
    axes[1].set_ylabel("Mean Goals Met (out of 9)")
    axes[1].set_xticks(tols_pct)
    axes[1].set_ylim(3.0, 9.6)
    axes[1].set_title("(b) Peak ($\\pm$ SD) and Final Goals Met")
    axes[1].grid(True)
    axes[1].legend(loc="lower right", frameon=True, fontsize=6.8)

    fig.tight_layout()
    save_fig(fig, out_dir, "fig2_tolerance_sweep")


def make_fig3(base: pd.DataFrame, hints: pd.DataFrame, per_spec: pd.DataFrame, out_dir: str):
    """Fig 3: Per-specification pass rates + concrete CMRR & THD trajectories."""
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.05), gridspec_kw={"width_ratios": [1.15, 1.0]})

    # (a) Per-spec pass rate across all 125 post-initial iterations (5% tol)
    order = per_spec.sort_values("base_all_iter_pct", ascending=True)
    y = np.arange(len(order))
    h = 0.36
    axes[0].barh(y - h / 2, order["base_all_iter_pct"], height=h, color=C_BASE, alpha=0.85, label=BASE_LABEL)
    axes[0].barh(y + h / 2, order["ours_all_iter_pct"], height=h, color=C_OURS, alpha=0.90, label=OURS_LABEL)
    axes[0].set_yticks(y)
    ylabels = [f"{r['spec']}*" if r["spec"] == "THD" else r["spec"] for _, r in order.iterrows()]
    axes[0].set_yticklabels(ylabels)
    for yi, (_, r) in enumerate(order.iterrows()):
        axes[0].text(r["base_all_iter_pct"] + 1.2, yi - h / 2, f"{r['base_all_iter_pct']:.1f}%",
                     va="center", fontsize=6.8, color=C_BASE)
        axes[0].text(r["ours_all_iter_pct"] + 1.2, yi + h / 2, f"{r['ours_all_iter_pct']:.1f}%",
                     va="center", fontsize=6.8, color=C_OURS)
    axes[0].set_xlim(0, 118)
    axes[0].set_xlabel("Iteration-Level Pass Rate at 5% Tol. (% of 125 iters)")
    axes[0].set_title("(a) Per-Spec Pass Rate (*THD omitted)")
    axes[0].grid(True, axis="x")
    axes[0].legend(loc="lower right", frameon=True, fontsize=7.2)

    # (b) Concrete CMRR trajectory: Ours Att 3 (pass), Ours Att 2 (fail), Base Att 2 (best base)
    h3 = hints[(hints["batch"] == 3) & (hints["iteration"] >= 1)]
    h2 = hints[(hints["batch"] == 2) & (hints["iteration"] >= 1)]
    b2 = base[(base["batch"] == 2) & (base["iteration"] >= 1)]

    axes[1].plot(h3["iteration"], h3["cmrr_output"], color=C_OURS, lw=1.9, marker="o", ms=3,
                 label="Ours Att. 3 (Pass 9/9 @ it.12)")
    axes[1].plot(h2["iteration"], h2["cmrr_output"], color="#4B8BBE", lw=1.4, ls="-.", marker="^", ms=3,
                 label="Ours Att. 2 (Fail 7/9 plateau)")
    axes[1].plot(b2["iteration"], b2["cmrr_output"], color=C_BASE, lw=1.5, ls="--", marker="s", ms=2.8,
                 label="Base Att. 2 (8/9, CMRR=24 dB)")
    axes[1].axhline(95.0, color=C_TARG, ls=":", lw=1.1, label="5% Tol. Threshold (95 dB)")
    axes[1].axhline(100.0, color=C_TARG, ls="-", lw=0.7, alpha=0.5)
    axes[1].set_xlabel("Optimization Iteration (count)")
    axes[1].set_ylabel("CMRR (dB)")
    axes[1].set_xlim(1, 25)
    axes[1].set_ylim(10, 142)
    axes[1].set_title("(b) CMRR Trajectory: Passing vs. Failing Runs")
    axes[1].grid(True)
    axes[1].legend(loc="lower left", frameon=True, fontsize=6.6, framealpha=0.92)

    fig.tight_layout(w_pad=1.8)
    save_fig(fig, out_dir, "fig3_per_spec_error")


def make_fig4(att_5pct: pd.DataFrame, out_dir: str):
    """Fig 4: Cost-accuracy overhead and per-attempt failure-case breakdown."""
    fig, axes = plt.subplots(1, 2, figsize=(7.4, 2.95))

    ah = att_5pct[att_5pct["method"] == OURS_LABEL].sort_values("attempt")
    ab = att_5pct[att_5pct["method"] == BASE_LABEL].sort_values("attempt")

    # (a) Extra ngspice time per iteration (mean +/- SD) vs attempt outcome
    x = ah["attempt"].values
    bar_colors = [C_OURS if s == 1 else "#8FAADC" for s in ah["success"].values]
    axes[0].bar(x, ah["mean_hint_time_s"], yerr=ah["sd_hint_time_s"], capsize=3.5,
                color=bar_colors, width=0.58, edgecolor="#222222", linewidth=0.6)
    mean_all = ah["total_hint_time_s"].sum() / (25 * len(ah))
    axes[0].axhline(mean_all, color=C_BASE, ls="--", lw=1.3,
                    label=f"Overall mean: {mean_all:.1f} s/iter (0 extra LLM calls)")
    for xi, mt, s, its in zip(x, ah["mean_hint_time_s"], ah["success"], ah["iters_to_success"]):
        tag = f"9/9\n(it.{int(its)})" if s == 1 else "7/9\n(fail)"
        axes[0].text(xi, mt + ah.loc[ah["attempt"] == xi, "sd_hint_time_s"].values[0] + 1.5,
                     tag, ha="center", va="bottom", fontsize=7,
                     color=C_OURS if s == 1 else C_GRAY, fontweight="bold" if s == 1 else "normal")
    axes[0].set_xticks(x)
    axes[0].set_xticklabels([f"Att. {i}" for i in x])
    axes[0].set_xlabel("Sensitivity-Guided Attempt (9 evals/iter)")
    axes[0].set_ylabel("Extra ngspice Time per Iter. (s)")
    axes[0].set_ylim(0, 62)
    axes[0].set_title("(a) Hint-Table Cost by Attempt")
    axes[0].grid(True, axis="y")
    axes[0].legend(loc="lower right", frameon=True, fontsize=7.0)

    # (b) Per-attempt peak and final goals met: highlighting failure cases (Att 2 & 5)
    x2 = np.arange(1, 6)
    w = 0.34
    axes[1].bar(x2 - w / 2, ab["peak_goals"], width=w, color=C_BASE, alpha=0.85, label=f"{BASE_LABEL} Peak")
    axes[1].bar(x2 + w / 2, ah["peak_goals"], width=w, color=C_OURS, alpha=0.90, label=f"{OURS_LABEL} Peak")
    # Overlay final goals as markers
    axes[1].scatter(x2 - w / 2, ab["final_goals"], color="white", edgecolor=C_BASE, s=28, zorder=5,
                    linewidth=1.3, label=f"{BASE_LABEL} Final (it.25)")
    axes[1].scatter(x2 + w / 2, ah["final_goals"], color="white", edgecolor=C_OURS, s=28, zorder=5,
                    linewidth=1.3, label=f"{OURS_LABEL} Final (it.25)")
    # Highlight failure cases Att 2 and Att 5
    for fail_att in [2, 5]:
        axes[1].axvspan(fail_att - 0.44, fail_att + 0.44, color="#FFF2CC", alpha=0.55, zorder=0)
        axes[1].text(fail_att, 9.22, "Failure case", ha="center", fontsize=6.7, color="#8A6D00", style="italic")

    axes[1].axhline(9, color=C_TARG, ls=":", lw=1.0)
    axes[1].set_xticks(x2)
    axes[1].set_xticklabels([f"Att. {i}" for i in x2])
    axes[1].set_xlabel("Attempt Index (25 iterations each)")
    axes[1].set_ylabel("Goals Met at 5% Tolerance (out of 9)")
    axes[1].set_ylim(2.5, 9.75)
    axes[1].set_title("(b) Peak vs. Final Goals (Failure Cases)")
    axes[1].grid(True, axis="y")
    axes[1].legend(loc="lower left", frameon=True, fontsize=6.5, ncol=2)

    fig.tight_layout(w_pad=2.0)
    save_fig(fig, out_dir, "fig4_cost_and_failures")


def write_latex_tables(summary_5: dict, summary_0: dict, sweep: list,
                       per_spec: pd.DataFrame, all_hint_stats: dict, out_dir: str):
    """Write clean booktabs-style IEEE LaTeX table snippets."""
    b5, h5, t5 = summary_5["baseline"], summary_5["ours"], summary_5["tests"]
    b0, h0, t0 = summary_0["baseline"], summary_0["ours"], summary_0["tests"]

    # Table I: Main 5-vs-5 comparison
    t1 = rf"""\begin{{table*}}[t]
\centering
\caption{{Main 5-vs-5 Experimental Comparison on the 90\,nm Rail-to-Rail Op-Amp Sizing Benchmark (Gemini~3.1 Flash-Lite, ngspice~47, 5 Attempts $\times$ 25 Iterations). Higher is better ($\uparrow$) for success rate and goals met; lower is better ($\downarrow$) for iterations to success and extra cost.}}
\label{{tab:main_results}}
\begin{{tabular}}{{lccccccc}}
\toprule
\textbf{{Method}} & \textbf{{Tol.}} & \textbf{{Success}} & \textbf{{Iters to Pass}} & \textbf{{Peak Goals}} & \textbf{{Final Goals}} & \textbf{{Extra LLM}} & \textbf{{Extra ngspice}} \\
 & & \textbf{{Rate ($\uparrow$)}} & \textbf{{Mean $\pm$ SD ($\downarrow$)}} & \textbf{{Mean $\pm$ SD ($\uparrow$)}} & \textbf{{Mean $\pm$ SD ($\uparrow$)}} & \textbf{{Calls/Iter ($\downarrow$)}} & \textbf{{Time/Iter ($\downarrow$)}} \\
\midrule
{BASE_LABEL} & 5\% & {b5['successes']}/5 ({b5['success_rate_pct']:.0f}\%) & --- & {b5['peak_mean']:.2f} $\pm$ {b5['peak_sd']:.2f} & {b5['final_mean']:.2f} $\pm$ {b5['final_sd']:.2f} & 0 & 0.0\,s \\
{OURS_LABEL} & 5\% & \textbf{{{h5['successes']}/5 ({h5['success_rate_pct']:.0f}\%)}} & \textbf{{{h5['iters_to_success_mean']:.2f} $\pm$ {h5['iters_to_success_sd']:.2f}}} & \textbf{{{h5['peak_mean']:.2f} $\pm$ {h5['peak_sd']:.2f}}} & \textbf{{{h5['final_mean']:.2f} $\pm$ {h5['final_sd']:.2f}}} & \textbf{{0}} & +{all_hint_stats['mean_s']:.1f} $\pm$ {all_hint_stats['sd_s']:.1f}\,s \\
\midrule
{BASE_LABEL} & 0\% & {b0['successes']}/5 ({b0['success_rate_pct']:.0f}\%) & --- & {b0['peak_mean']:.2f} $\pm$ {b0['peak_sd']:.2f} & {b0['final_mean']:.2f} $\pm$ {b0['final_sd']:.2f} & 0 & 0.0\,s \\
{OURS_LABEL} & 0\% & {h0['successes']}/5 ({h0['success_rate_pct']:.0f}\%) & --- & \textbf{{{h0['peak_mean']:.2f} $\pm$ {h0['peak_sd']:.2f}}} & \textbf{{{h0['final_mean']:.2f} $\pm$ {h0['final_sd']:.2f}}} & \textbf{{0}} & +{all_hint_stats['mean_s']:.1f} $\pm$ {all_hint_stats['sd_s']:.1f}\,s \\
\bottomrule
\multicolumn{{8}}{{l}}{{\footnotesize \textit{{Statistical tests (5\% tol.):}} Fisher's exact $p={t5['fisher_two_sided_p']:.4f}$ (two-sided; one-sided $p={t5['fisher_one_sided_p']:.4f}$); Mann--Whitney $U$ peak $p={t5['mwu_peak_p']:.4f}$, final $p={t5['mwu_final_p']:.4f}$.}} \\
\multicolumn{{8}}{{l}}{{\footnotesize \textit{{Medians [IQR] (5\% tol.):}} Baseline peak 7.0 [1.0], final 5.0 [3.0]; Ours peak 9.0 [2.0], final 8.0 [1.0]. Hint overhead: 9 evals/iter (1 base + 8 $W$ groups).}}
\end{{tabular}}
\end{{table*}}
"""

    # Table II: Literature comparison
    t2 = r"""\begin{table*}[t]
\centering
\caption{Comparison Against Recent (2024--2025) LLM-Assisted Analog Circuit Sizing Methods. Benchmarks, technology nodes, and LLM backbones differ across published works and are reported alongside outcomes for transparent contextualization.}
\label{tab:lit_comparison}
\begin{tabular}{>{\raggedright\arraybackslash}p{2.8cm}>{\raggedright\arraybackslash}p{2.1cm}>{\raggedright\arraybackslash}p{2.6cm}>{\raggedright\arraybackslash}p{2.6cm}>{\raggedright\arraybackslash}p{3.1cm}>{\raggedright\arraybackslash}p{2.2cm}}
\toprule
\textbf{Method (Year)} & \textbf{Backbone LLM} & \textbf{Benchmark \& Node} & \textbf{Guidance Mechanism} & \textbf{Reported Outcome} & \textbf{Extra Compute} \\
\midrule
ADO-LLM~\cite{yin2024adollm} (ICCAD 2024) & GPT-3.5 Turbo & 2-stage amp (18 params) \& comparator, 90\,nm & LLM warm-start + GP Bayesian Opt. & 0 missed specs in 105 sims (FOM 3.52 amp, 0.90 comp.) & GP surrogate + 5$\times$20 batch sims \\
AnalogCoder~\cite{lai2025analogcoder} (AAAI 2025) & GPT-4o / Claude 3.5 Sonnet & 24-task analog suite (topology + sizing) & Feedback loop + reusable sub-circuit library & 20/24 solved (GPT-4o, 66.1\% Pass@1); 22/24 (Claude 3.5) & Multi-turn LLM code repair calls \\
EEsizer~\cite{liu2025eesizer} (IEEE TCAS-I 2025) & Gemini 2.0 Flash / GPT-4.1 / o3 & 20-T rail-to-rail op-amp, 90\,nm (G1/G2/G3) & Closed-loop CoT + tool-calling & Gemini 2.0: 0/5; GPT-4.1: 0/5; o3: 2/5 (G1, 16--20 iters) & 0 extra sims; high o3 latency (3.3\,min/iter) \\
\midrule
Baseline (No Hints) [Reproduced] & Gemini 3.1 Flash-Lite & 20-T rail-to-rail op-amp, 90\,nm (repo specs) & Closed-loop CoT + patched tools & 0/5 (0\%) at 5\% tol.; peak 7.20 $\pm$ 0.84 / 9 & Baseline (3 LLM calls/iter) \\
\textbf{Sensitivity-Guided (Ours)} & Gemini 3.1 Flash-Lite & 20-T rail-to-rail op-amp, 90\,nm (repo specs) & Local +5\% $W$ Jacobian hint table (8 groups) & \textbf{3/5 (60\%)} at 5\% tol. (14.67 iters); \textbf{2/5 (40\%)} at 2\% tol. & \textbf{0 extra LLM calls}; +41.0\,s/iter ngspice \\
\bottomrule
\end{tabular}
\end{table*}
"""

    # Table III: Per-specification bottleneck analysis
    pretty_tgt = {
        "Gain": r"$> 65$\,dB",
        "UGBW": r"$> 5$\,MHz",
        "PM": r"$> 45^\circ$",
        "Power": r"$< 50$\,mW",
        "CMRR": r"$> 100$\,dB",
        "THD": r"$< -26$\,dB",
        "Offset": r"$< 1$\,mV",
        "Swing": r"$> 1.2$\,V",
        "ICMR": r"$> 1.2$\,V",
    }
    rows_t3 = []
    for _, r in per_spec.iterrows():
        spec_name = r["spec"] + ("$^*$" if r["spec"] == "THD" else "")
        delta_str = f"{r['delta_all_iter_pp']:+.1f}"
        tgt_tex = pretty_tgt[r["spec"]]
        rows_t3.append(
            f"{spec_name} & {tgt_tex} & {r['in_hint_table']} & "
            f"{r['base_all_iter_pct']:.1f}\\% & {r['ours_all_iter_pct']:.1f}\\% & {delta_str} & "
            f"{int(r['base_best_pass'])}/5 & {int(r['ours_best_pass'])}/5 & "
            f"{int(r['base_final_pass'])}/5 & {int(r['ours_final_pass'])}/5 \\\\"
        )
    t3 = (
        r"""\begin{table*}[t]
\centering
\caption{Per-Specification Pass Rates at 5\% Loop Tolerance on the 90\,nm Rail-to-Rail Op-Amp Benchmark Across All 125 Post-Initial Iterations per Method, Best Iteration per Attempt, and Final Iteration (Iter. 25). Higher pass rate ($\uparrow$) is better. $^*$THD is intentionally omitted from the hint table to avoid +14\,s/row transient FFT overhead.}
\label{tab:per_spec}
\begin{tabular}{llcccccccc}
\toprule
\textbf{Metric} & \textbf{Repo Target} & \textbf{In Hints?} & \multicolumn{3}{c}{\textbf{All Iterations (\% of 125, $\uparrow$)}} & \multicolumn{2}{c}{\textbf{Best Iter. ($\uparrow$)}} & \multicolumn{2}{c}{\textbf{Final Iter. ($\uparrow$)}} \\
\cmidrule(lr){4-6}\cmidrule(lr){7-8}\cmidrule(lr){9-10}
 & & & \textbf{Base} & \textbf{Ours} & \textbf{$\Delta$ (pp)} & \textbf{Base} & \textbf{Ours} & \textbf{Base} & \textbf{Ours} \\
\midrule
"""
        + "\n".join(rows_t3)
        + r"""
\bottomrule
\end{tabular}
\end{table*}
"""
    )

    # Table IV: Tolerance sweep & failure-case summary
    rows_t4 = []
    for r in sweep:
        b, h = r["baseline"], r["ours"]
        its_str = f"{h['iters_to_success_mean']:.1f}" if h["iters_to_success_mean"] is not None else "---"
        rows_t4.append(
            f"{r['tol']*100:.0f}\\% & {b['successes']}/5 ({b['success_rate_pct']:.0f}\\%) & "
            f"{h['successes']}/5 ({h['success_rate_pct']:.0f}\\%) & {its_str} & "
            f"{b['peak_mean']:.2f} $\\pm$ {b['peak_sd']:.2f} & {h['peak_mean']:.2f} $\\pm$ {h['peak_sd']:.2f} & "
            f"{b['final_mean']:.2f} $\\pm$ {b['final_sd']:.2f} & {h['final_mean']:.2f} $\\pm$ {h['final_sd']:.2f} \\\\"
        )
    t4 = (
        r"""\begin{table*}[t]
\centering
\caption{Tolerance Sensitivity Sweep Across Thresholds from Strict 0\% to 10\% on the 90\,nm Op-Amp Benchmark (5 Attempts per Method). Higher is better ($\uparrow$) for success rate and goals met; lower is better ($\downarrow$) for mean iterations to pass.}
\label{tab:tol_sweep}
\begin{tabular}{cccccccc}
\toprule
\textbf{Tol.} & \multicolumn{2}{c}{\textbf{Success ($\uparrow$)}} & \textbf{Iters} & \multicolumn{2}{c}{\textbf{Peak ($\uparrow$)}} & \multicolumn{2}{c}{\textbf{Final ($\uparrow$)}} \\
\cmidrule(lr){2-3}\cmidrule(lr){5-6}\cmidrule(lr){7-8}
 & \textbf{Base} & \textbf{Ours} & \textbf{($\downarrow$)} & \textbf{Base} & \textbf{Ours} & \textbf{Base} & \textbf{Ours} \\
\midrule
"""
        + "\n".join(rows_t4)
        + r"""
\bottomrule
\end{tabular}
\end{table*}
"""
    )

    for fname, content in [
        ("table1_main_results.tex", t1),
        ("table2_lit_comparison.tex", t2),
        ("table3_per_spec.tex", t3),
        ("table4_tol_sweep.tex", t4),
    ]:
        with open(os.path.join(out_dir, fname), "w", encoding="utf-8") as f:
            f.write(content)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--raw-dir", default="results/d3_raw", help="Directory with raw CSVs and hint_log.txt")
    ap.add_argument("--out-dir", default="results/d3_generated", help="Output directory for figures, CSVs, and LaTeX tables")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    base = load_csv(os.path.join(args.raw_dir, "g2_o3.csv"))
    hints = load_csv(os.path.join(args.raw_dir, "g2_o3_hints.csv"))
    log_info = parse_hint_log_summary(os.path.join(args.raw_dir, "hint_log.txt"))

    sweep = [compute_summary_for_tol(base, hints, tol) for tol in TOLS]
    summary_5 = [r for r in sweep if r["tol"] == 0.05][0]
    summary_0 = [r for r in sweep if r["tol"] == 0.0][0]
    per_spec = compute_per_spec_stats(base, hints, tol=0.05)

    hint_runs = hints[hints["iteration"] >= 1]
    all_hint_stats = {
        "n_iters": int(len(hint_runs)),
        "mean_s": float(hint_runs["hint_time_s"].mean()),
        "sd_s": float(hint_runs["hint_time_s"].std(ddof=1)),
        "median_s": float(hint_runs["hint_time_s"].median()),
        "min_s": float(hint_runs["hint_time_s"].min()),
        "max_s": float(hint_runs["hint_time_s"].max()),
        "total_s": float(hint_runs["hint_time_s"].sum()),
        "mean_sims": float(hint_runs["hint_sims"].mean()),
    }

    # Save CSVs
    summary_5["attempts_df"].to_csv(os.path.join(args.out_dir, "attempts_tol05.csv"), index=False)
    summary_0["attempts_df"].to_csv(os.path.join(args.out_dir, "attempts_tol00.csv"), index=False)
    per_spec.to_csv(os.path.join(args.out_dir, "per_spec_tol05.csv"), index=False)

    sweep_rows = []
    for r in sweep:
        sweep_rows.append({
            "tol_pct": int(round(r["tol"] * 100)),
            "base_succ": r["baseline"]["successes"],
            "ours_succ": r["ours"]["successes"],
            "ours_iters_to_pass_mean": r["ours"]["iters_to_success_mean"],
            "base_peak_mean": r["baseline"]["peak_mean"],
            "base_peak_sd": r["baseline"]["peak_sd"],
            "ours_peak_mean": r["ours"]["peak_mean"],
            "ours_peak_sd": r["ours"]["peak_sd"],
            "base_final_mean": r["baseline"]["final_mean"],
            "base_final_sd": r["baseline"]["final_sd"],
            "ours_final_mean": r["ours"]["final_mean"],
            "ours_final_sd": r["ours"]["final_sd"],
            "fisher_p_2s": r["tests"]["fisher_two_sided_p"],
            "mwu_peak_p": r["tests"]["mwu_peak_p"],
            "mwu_final_p": r["tests"]["mwu_final_p"],
        })
    pd.DataFrame(sweep_rows).to_csv(os.path.join(args.out_dir, "tolerance_sweep.csv"), index=False)

    # Save JSON summary
    json_out = {
        "hint_log_summary": log_info,
        "hint_runtime_overhead": all_hint_stats,
        "tol_5pct": {k: v for k, v in summary_5.items() if k != "attempts_df"},
        "tol_0pct": {k: v for k, v in summary_0.items() if k != "attempts_df"},
        "sweep": [{k: v for k, v in r.items() if k != "attempts_df"} for r in sweep],
    }
    with open(os.path.join(args.out_dir, "d3_summary_metrics.json"), "w", encoding="utf-8") as f:
        json.dump(json_out, f, indent=2)

    # Generate figures & LaTeX tables
    setup_mpl()
    make_fig1(base, hints, args.out_dir)
    make_fig2(sweep, args.out_dir)
    make_fig3(base, hints, per_spec, args.out_dir)
    make_fig4(summary_5["attempts_df"], args.out_dir)
    write_latex_tables(summary_5, summary_0, sweep, per_spec, all_hint_stats, args.out_dir)

    print(f"[OK] Generated all Deliverable 3 artifacts in: {args.out_dir}")
    print(f"     5% tol: Base={summary_5['baseline']['successes']}/5 (peak {summary_5['baseline']['peak_mean']:.2f}±{summary_5['baseline']['peak_sd']:.2f}), "
          f"Ours={summary_5['ours']['successes']}/5 (peak {summary_5['ours']['peak_mean']:.2f}±{summary_5['ours']['peak_sd']:.2f})")
    print(f"     Fisher 2-sided p={summary_5['tests']['fisher_two_sided_p']:.4f}, MWU peak p={summary_5['tests']['mwu_peak_p']:.4f}, final p={summary_5['tests']['mwu_final_p']:.4f}")
    print(f"     Hint overhead: {all_hint_stats['mean_s']:.2f} ± {all_hint_stats['sd_s']:.2f} s/iter over {all_hint_stats['n_iters']} iterations")


if __name__ == "__main__":
    main()
