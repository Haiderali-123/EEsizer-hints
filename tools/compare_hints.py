"""
Compare the plain EEsizer loop (baseline CSV) with the hint-table loop (hints CSV).

    python tools/compare_hints.py
    python tools/compare_hints.py --baseline agent_test_gemini/output/90nm/g2_o3.csv --hints agent_test_gemini/output/90nm/g2_o3_hints.csv
    python tools/compare_hints.py --tol 0.05        # use the loop's own 5 % pass tolerance instead of the strict repo targets

Both CSVs hold one block of rows per attempt: iteration 0 (initial circuit), 1, 2, ... ; a new attempt starts at every
iteration == 0  ->  batch = (iteration == 0).cumsum().

A goal counts as met when (strict repo targets, evaluated on the logged numbers):
  gain > 65 dB, UGBW > 5 MHz, phase margin > 45 deg, power < 0.05 W, CMRR > 100 dB, THD < -26 dB,
  offset < 0.001 V, output swing > 1.2 V, ICMR > 1.2 V          (empty / NaN = not met)
An attempt succeeds when all 9 goals are met in the same iteration (iteration >= 1).

Writes (next to --out, default: current folder):  hints_compare_attempts.csv, hints_compare_summary.csv, hints_compare.png
"""
import argparse, os, sys
import numpy as np
import pandas as pd

# column, label, target, 'ge' (>=) or 'le' (<=), strict repo target
GOALS = [('gain_output', 'Gain', 65.0, 'ge'), ('ubw_output', 'UGBW', 5e6, 'ge'), ('pm_output', 'PM', 45.0, 'ge'),
         ('pr_output', 'Power', 0.05, 'le'), ('cmrr_output', 'CMRR', 100.0, 'ge'), ('thd_output', 'THD', -26.0, 'le'),
         ('input_offset_output', 'Offset', 0.001, 'le'), ('output_swing_output', 'Swing', 1.2, 'ge'),
         ('icmr_output', 'ICMR', 1.2, 'ge')]
NUM_COLS = [g[0] for g in GOALS] + ['tr_gain_output', 'iteration', 'hint_sims', 'hint_time_s']


def load(path):
    df = pd.read_csv(path)
    for c in NUM_COLS:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors='coerce')
        elif c in ('hint_sims', 'hint_time_s'):
            df[c] = np.nan
        else:
            df[c] = np.nan
    df['batch'] = (df['iteration'] == 0).cumsum()
    return df


def met_matrix(df, tol):
    out = pd.DataFrame(index=df.index)
    for col, lab, tgt, kind in GOALS:
        v = df[col]
        if kind == 'ge':
            out[lab] = v >= tgt - abs(tgt) * tol if tol else v > tgt
        else:
            out[lab] = v <= tgt + abs(tgt) * tol if tol else v < tgt
        out[lab] = out[lab] & v.notna()
    return out


def per_attempt(df, label, tol, max_attempts=None):
    met = met_matrix(df, tol)
    df = df.assign(goals=met.sum(axis=1))
    rows, curves = [], {}
    for b, g in df.groupby('batch'):
        if b == 0 or (max_attempts and b > max_attempts):
            continue
        run = g[g['iteration'] >= 1]
        if run.empty:
            continue
        m = met.loc[run.index]
        goals = m.sum(axis=1)
        full = run.loc[goals == len(GOALS), 'iteration']
        best_i = int(run.loc[goals.idxmax(), 'iteration'])
        rows.append({'setup': label, 'attempt': int(b), 'iterations_run': int(run['iteration'].max()),
                     'success': bool(len(full)), 'iterations_to_success': float(full.min()) if len(full) else np.nan,
                     'max_goals_met': int(goals.max()), 'best_iteration': best_i,
                     'final_goals_met': int(goals.iloc[-1]),
                     'goals_ever_met': ','.join(l for l in m.columns if m[l].any()),
                     'mean_hint_time_s': float(run['hint_time_s'].mean()) if run['hint_time_s'].notna().any() else np.nan,
                     'mean_hint_evals': float(run['hint_sims'].mean()) if run['hint_sims'].notna().any() else np.nan})
        curves[int(b)] = pd.Series(goals.values, index=run['iteration'].astype(int).values)
    return pd.DataFrame(rows), curves, met


def summarise(att):
    out = []
    for setup, g in att.groupby('setup', sort=False):
        ok = g[g['success']]
        out.append({'setup': setup, 'attempts': len(g), 'successes': int(g['success'].sum()),
                    'success_rate': round(g['success'].mean(), 3),
                    'mean_iters_to_success': round(ok['iterations_to_success'].mean(), 2) if len(ok) else np.nan,
                    'mean_max_goals_met': round(g['max_goals_met'].mean(), 2), 'best_max_goals_met': int(g['max_goals_met'].max()),
                    'mean_final_goals_met': round(g['final_goals_met'].mean(), 2),
                    'mean_hint_time_s_per_iter': round(g['mean_hint_time_s'].mean(), 1) if g['mean_hint_time_s'].notna().any() else np.nan})
    return pd.DataFrame(out)


def plot(curves_by_setup, att, met_by_setup, png):
    import matplotlib
    if not os.environ.get('DISPLAY') and os.name != 'nt':
        matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    colors = {s: c for s, c in zip(curves_by_setup, ['tab:gray', 'tab:red', 'tab:blue'])}
    fig, ax = plt.subplots(1, 3, figsize=(17, 4.8), gridspec_kw={'width_ratios': [1.3, 1, 1.1]})
    # (a) best-so-far goals met vs iteration
    for s, curves in curves_by_setup.items():
        if not curves:
            continue
        maxit = max(int(c.index.max()) for c in curves.values())
        xs = np.arange(1, maxit + 1)
        mat = []
        for c in curves.values():
            best = c.reindex(xs).ffill().fillna(0).cummax()
            ax[0].plot(xs, best.values, color=colors[s], alpha=0.25, lw=1)
            mat.append(best.values)
        ax[0].plot(xs, np.mean(mat, axis=0), color=colors[s], lw=2.8, label=f'{s} (mean of {len(mat)} attempts)')
    ax[0].axhline(len(GOALS), color='green', ls='--', lw=1)
    ax[0].text(1, len(GOALS) + 0.1, 'all 9 goals', color='green', fontsize=9)
    ax[0].set_ylim(0, len(GOALS) + 0.8)
    ax[0].set_xlabel('Iteration'); ax[0].set_ylabel('Goals met so far (best, out of 9)')
    ax[0].set_title('(a) Progress per iteration'); ax[0].legend(loc='lower right', fontsize=9); ax[0].grid(alpha=0.25)
    # (b) max goals per attempt
    setups = list(curves_by_setup)
    width = 0.8 / max(1, len(setups))
    for k, s in enumerate(setups):
        g = att[att['setup'] == s]
        x = g['attempt'].values + (k - (len(setups) - 1) / 2) * width
        ax[1].bar(x, g['max_goals_met'].values, width=width * 0.95, color=colors[s], label=s)
        for xi, yi, ok in zip(x, g['max_goals_met'].values, g['success'].values):
            ax[1].text(xi, yi + 0.1, '✔' if ok else str(yi), ha='center', fontsize=9)
    ax[1].axhline(len(GOALS), color='green', ls='--', lw=1)
    ax[1].set_ylim(0, len(GOALS) + 0.8)
    ax[1].set_xlabel('Attempt'); ax[1].set_ylabel('Max goals met in the attempt')
    ax[1].set_title('(b) Best result of each attempt'); ax[1].legend(fontsize=9)
    ax[1].set_xticks(sorted(att['attempt'].unique()))
    # (c) which goals were ever met (fraction of attempts)
    labs = [g[1] for g in GOALS]
    for k, s in enumerate(setups):
        g = att[att['setup'] == s]
        frac = [np.mean([l in str(r).split(',') for r in g['goals_ever_met']]) for l in labs]
        ax[2].barh(np.arange(len(labs)) + (k - (len(setups) - 1) / 2) * width, frac, height=width * 0.95, color=colors[s], label=s)
    ax[2].set_yticks(np.arange(len(labs))); ax[2].set_yticklabels(labs); ax[2].invert_yaxis()
    ax[2].set_xlim(0, 1.05); ax[2].set_xlabel('Fraction of attempts that met the goal at least once')
    ax[2].set_title('(c) Which goals get met'); ax[2].legend(fontsize=9, loc='lower right')
    fig.tight_layout()
    fig.savefig(png, dpi=200)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--baseline', default=os.path.join('agent_test_gemini', 'output', '90nm', 'g2_o3.csv'))
    ap.add_argument('--hints', default=os.path.join('agent_test_gemini', 'output', '90nm', 'g2_o3_hints.csv'))
    ap.add_argument('--out', default='.', help='folder for the result files')
    ap.add_argument('--tol', type=float, default=0.0, help='pass tolerance (0 = strict repo targets, 0.05 = the loop\'s own 5%%)')
    ap.add_argument('--max-attempts', type=int, default=None, help='only use the first N attempts of each CSV')
    ap.add_argument('--baseline-label', default='baseline (no hints)')
    ap.add_argument('--hints-label', default='with hint table')
    a = ap.parse_args()

    atts, curves_by, mets = [], {}, {}
    for path, label in ((a.baseline, a.baseline_label), (a.hints, a.hints_label)):
        if not os.path.exists(path):
            print(f'[skip] {label}: file not found: {path}')
            continue
        att, curves, met = per_attempt(load(path), label, a.tol, a.max_attempts)
        if att.empty:
            print(f'[skip] {label}: no complete attempts in {path}')
            continue
        atts.append(att); curves_by[label] = curves; mets[label] = met
    if not atts:
        sys.exit('nothing to compare')
    att = pd.concat(atts, ignore_index=True)
    summ = summarise(att)
    os.makedirs(a.out, exist_ok=True)
    p_att, p_sum, p_png = (os.path.join(a.out, n) for n in ('hints_compare_attempts.csv', 'hints_compare_summary.csv', 'hints_compare.png'))
    att.to_csv(p_att, index=False); summ.to_csv(p_sum, index=False)
    plot(curves_by, att, mets, p_png)
    pd.set_option('display.width', 220); pd.set_option('display.max_columns', 30)
    tg = ', '.join('%s %s %g' % (l, '>' if k == 'ge' else '<', t) for _, l, t, k in GOALS)
    print(f"\nTargets: {tg}  (tolerance {a.tol:g})")
    print('\nPer attempt:'); print(att.drop(columns=['goals_ever_met']).to_string(index=False))
    print('\nSummary:'); print(summ.to_string(index=False))
    print(f'\nwritten: {p_att}\n         {p_sum}\n         {p_png}')


if __name__ == '__main__':
    main()
