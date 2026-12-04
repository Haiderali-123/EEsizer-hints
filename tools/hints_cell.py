# [novelty hints] Sensitivity-guided prompting ("hint table").
#
# Before every LLM resize, the CURRENT netlist is re-simulated with ngspice a few times, each time with the width W
# (optionally also L) of one transistor group made +5 % bigger.  The change of every performance metric is collected
# into a small text table ("what happens to gain / UGBW / PM / ... if I enlarge this device group a little") and put
# into the optimisation and sizing prompts.  No extra LLM calls are made - only extra ngspice runs on this computer.
# All extra simulations run in their own scratch folder (output/hints_scratch), so the normal output/*.dat and
# output/*.cir files of the optimisation loop are never touched.
import contextlib, glob, io, math

def hints_enabled():
    """EESIZER_HINTS=1 (default in this notebook) -> use the hint table;  EESIZER_HINTS=0 -> plain EEsizer loop."""
    return os.getenv('EESIZER_HINTS', '1').strip().lower() not in ('0', 'false', 'no', 'off', '')

def hint_csv_path():
    """CSV of this notebook.  Hints on -> g2_o3_hints.csv, hints off -> g2_o3_nohints.csv (never the baseline g2_o3.csv)."""
    return os.getenv('EESIZER_CSV') or ('output/90nm/g2_o3_hints.csv' if hints_enabled() else 'output/90nm/g2_o3_nohints.csv')

# ---- transistor groups (matched pairs are perturbed together so the circuit stays symmetric) -------------------
# Order = priority.  Only the first EESIZER_HINT_MAX_GROUPS (default 8) groups are simulated; override the choice with
# EESIZER_HINT_GROUPS="M1+M2,M5,M19" (names of the devices in the netlist, '+' joins a matched pair).
HINT_GROUPS = [('M1', 'M2'), ('M3', 'M4'), ('M5',), ('M6',), ('M7', 'M8'), ('M13', 'M14'), ('M19',), ('M20',),
               ('M9', 'M10'), ('M11', 'M12'), ('M15', 'M17'), ('M16', 'M18')]
HINT_ROLES = {'M1+M2': 'nmos input pair', 'M3+M4': 'pmos input pair', 'M5': 'nmos tail source', 'M6': 'pmos tail source',
              'M7+M8': 'pmos load', 'M9+M10': 'pmos cascode', 'M11+M12': 'nmos cascode', 'M13+M14': 'nmos mirror',
              'M15+M17': 'nmos folded cascode', 'M16+M18': 'pmos folded cascode', 'M19': 'pmos output', 'M20': 'nmos output'}

# key, label, unit, display scale, higher is better?
HINT_METRICS = [('gain', 'Gain', 'dB', 1.0, True), ('ubw', 'UGBW', 'MHz', 1e-6, True), ('pm', 'PM', 'deg', 1.0, True),
                ('power', 'Power', 'mW', 1e3, False), ('cmrr', 'CMRR', 'dB', 1.0, True),
                ('offset', 'Offset', 'mV', 1e3, False), ('swing', 'Swing', 'V', 1.0, True),
                ('icmr', 'ICMR', 'V', 1.0, True), ('thd', 'THD', 'dB', 1.0, False)]

_SI = {'t': 1e12, 'g': 1e9, 'meg': 1e6, 'k': 1e3, 'm': 1e-3, 'u': 1e-6, 'n': 1e-9, 'p': 1e-12, 'f': 1e-15}

def _spice_float(tok):
    m = re.fullmatch(r'([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)(meg|[tgkmunpf])?[a-zA-Z]*', tok.strip(), re.I)
    if not m:
        return None
    return float(m.group(1)) * (_SI[m.group(2).lower()] if m.group(2) else 1.0)

def _mos_lines(netlist):
    """{device name: line index} of the MOSFET cards (outside .control blocks)."""
    lines, out, in_ctl = netlist.splitlines(), {}, False
    for i, ln in enumerate(lines):
        s = ln.strip().lower()
        if s.startswith('.control'): in_ctl = True
        if not in_ctl and re.match(r'^m\w*\s', ln.strip(), re.I):
            out[ln.split()[0].upper()] = i
        if s.startswith('.endc'): in_ctl = False
    return lines, out

def _scale_devices(netlist, names, param, factor):
    """Multiply W (or L) of the named devices by `factor`; None if a device or the value cannot be parsed."""
    lines, idx = _mos_lines(netlist)
    for n in names:
        if n not in idx:
            return None
        ln = lines[idx[n]]
        m = re.search(r'\b%s\s*=\s*([^\s]+)' % param, ln, re.I)
        v = _spice_float(m.group(1)) if m else None
        if v is None:
            return None
        lines[idx[n]] = ln[:m.start(1)] + ('%.6g' % (v * factor)) + ln[m.end(1):]
    return '\n'.join(lines) + '\n'

def _hint_groups(netlist):
    _, idx = _mos_lines(netlist)
    spec = os.getenv('EESIZER_HINT_GROUPS', '').strip()
    if spec:
        groups = [tuple(x.strip().upper() for x in g.split('+') if x.strip()) for g in spec.split(',') if g.strip()]
    else:
        groups = [g for g in HINT_GROUPS if all(n in idx for n in g)]
        if not groups:                      # unknown topology: every transistor on its own
            groups = [(n,) for n in idx]
        groups = groups[:int(os.getenv('EESIZER_HINT_MAX_GROUPS', '8'))]
    return [g for g in groups if all(n in idx for n in g)]

# ---- measurements (re-use the notebook's own metric functions, but inside a scratch folder) ---------------------
def _ac_interp():
    """UGBW and PM from output/output_ac.dat with log-frequency interpolation of the 0 dB crossing.
    (The notebook's own UGBW/PM pick grid points of the 10-points-per-decade AC sweep = +-26 % steps, far too coarse
    to see the effect of a 5 % size change.)"""
    d = np.genfromtxt('output/output_ac.dat', skip_header=1)
    f = d[:, 0]
    v = d[:, 1] + 1j * d[:, 2] if d.shape[1] == 3 else d[:, 4] + 1j * d[:, 5]
    g = 20 * np.log10(np.abs(v))
    ph = np.degrees(np.unwrap(np.angle(v)))
    k = np.where((g[:-1] >= 0) & (g[1:] < 0))[0]
    if len(k) == 0:
        return (float(f[-1]) if g[-1] >= 0 else 0.0), None
    k = k[0]
    t = g[k] / (g[k] - g[k + 1])
    fu = 10 ** (math.log10(f[k]) + t * (math.log10(f[k + 1]) - math.log10(f[k])))
    p = ph[k] + t * (ph[k + 1] - ph[k])
    p = (p + 180) % 360 - 180                      # wrap to [-180, 180) like np.angle
    p0 = np.degrees(np.angle(v[0]))
    if abs(abs(p0) - 180) <= 15:                   # same case split as the notebook's phase_margin()
        pm = abs(p)
    elif abs(p0) <= 15:
        pm = 180 - abs(p)
    else:
        pm = 0.0
    return float(fu), float(pm)

def _hint_eval(netlist, with_thd=False):
    """All hint metrics of one netlist (None where a measurement fails).  Must run inside the scratch folder."""
    res = {k: None for k, *_ in HINT_METRICS}
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink):
        try:
            run_ngspice(netlist, 'netlist')
        except Exception:
            return res
        def _try(key, fn):
            try:
                x = fn()
                x = x[0] if isinstance(x, tuple) else x
                x = float(x)
                res[key] = x if math.isfinite(x) else None
            except Exception:
                res[key] = None
        _try('gain', lambda: ac_gain('output_ac'))
        try:
            res['ubw'], res['pm'] = _ac_interp()
        except Exception:
            pass
        _try('power', lambda: stat_power('output_tran'))
        _try('swing', lambda: out_swing('output_dc'))
        _try('offset', lambda: offset('output_dc'))
        _try('icmr', lambda: ICMR('output_dc'))
        _try('cmrr', lambda: cmrr_tran(netlist))
        if with_thd:
            _try('thd', lambda: thd_input_range('output_tran'))
    return res

def _in_scratch(fn):
    root = os.getcwd()
    scratch = os.path.join(root, 'output', 'hints_scratch')
    os.makedirs(os.path.join(scratch, 'output'), exist_ok=True)
    for pat in ('ptm_*.txt', '*nm_bulk.txt'):
        for p in glob.glob(os.path.join(root, pat)) + glob.glob(os.path.join(root, 'output', pat)):
            for dst in (scratch, os.path.join(scratch, 'output')):
                t = os.path.join(dst, os.path.basename(p))
                if not os.path.exists(t):
                    shutil.copy(p, t)
    os.chdir(scratch)
    try:
        return fn()
    finally:
        os.chdir(root)

# ---- table text ------------------------------------------------------------------------------------------------
def _fmt(x, dec=2, sign=False):
    if x is None:
        return '--'
    return ('%+.*f' if sign else '%.*f') % (dec, x)

def _sig(x, sign=True):
    """3 significant digits without exponent; tiny values -> '0'."""
    if x is None:
        return '--'
    if abs(x) < 5e-4:
        return '0'
    d = max(0, 2 - int(math.floor(math.log10(abs(x)))))
    return ('%+.*f' if sign else '%.*f') % (d, x)

def _passed(key, val, tgt, higher):
    if val is None or tgt is None:
        return None
    return val >= tgt if higher else val <= tgt

def build_hint_text(base, rows, targets, pct, thd_now=None):
    base = dict(base)
    if base.get('thd') is None:
        base['thd'] = thd_now
    cur = ' | '.join('%s %s %s' % (lab, _fmt(None if base[k] is None else base[k] * sc, 2 if k not in ('offset', 'power') else 3), un)
                     for k, lab, un, sc, hi in HINT_METRICS if base.get(k) is not None)
    tgt = ' | '.join('%s %s %s' % (lab, ('>' if hi else '<') + _fmt(targets[k] * sc, 3 if k in ('offset', 'power') else 2), un)
                     for k, lab, un, sc, hi in HINT_METRICS if targets.get(k) is not None)
    failing = []
    for k, lab, un, sc, hi in HINT_METRICS:
        ok = _passed(k, base.get(k), targets.get(k), hi)
        if ok is False:
            failing.append('%s (%s %s, target %s%s)' % (lab, _fmt(base[k] * sc, 3 if k in ('offset', 'power') else 2), un,
                                                         '>' if hi else '<', _fmt(targets[k] * sc, 3 if k in ('offset', 'power') else 2)))
    cols = [(k, lab, un, sc, hi) for k, lab, un, sc, hi in HINT_METRICS if k != 'thd' or any(r['d'].get('thd') is not None for r in rows)]
    head = ['change for +%g%%' % pct] + ['d%s[%s]' % (lab, un) for k, lab, un, sc, hi in cols]
    table = [head]
    for r in rows:
        line = [r['label'] + (' (%s)' % r['role'] if r['role'] else '')]
        for k, lab, un, sc, hi in cols:
            d = r['d'].get(k)
            line.append(_sig(None if d is None else d * sc))
        table.append(line)
    w = [max(len(row[i]) for row in table) for i in range(len(head))]
    tbl = '\n'.join(' | '.join(c.ljust(w[i]) if i == 0 else c.rjust(w[i]) for i, c in enumerate(row)) for row in table)
    # best levers for the failing metrics (linear estimate from the table)
    levers = []
    for k, lab, un, sc, hi in cols:
        if _passed(k, base.get(k), targets.get(k), hi) is not False:
            continue
        cand = []
        for r in rows:
            d = r['d'].get(k)
            if d is None or abs(d) * sc < 5e-4:      # effect too small to matter
                continue
            better_when_bigger = (d > 0) == hi          # does enlarging this group move the metric the right way?
            cand.append((abs(d), r['group'], 'increase' if better_when_bigger else 'decrease', abs(d) * sc, r['param']))
        cand.sort(reverse=True)
        if cand:
            levers.append('- %s: ' % lab + '; '.join('%s %s of %s (improves it by about %s %s per %g%% step)' % (a, p, l, _sig(v, False), un, pct)
                                                       for _, l, a, v, p in cand[:2]))
    out = ["SENSITIVITY HINT TABLE (measured with ngspice on the CURRENT netlist; use it to decide WHICH transistors to resize and in WHICH direction)",
           "Each row = the change of every metric when W (or L, where the row says so) of that device group alone is made %g%% larger; "
           "making it smaller changes the metrics by roughly the opposite amount. Matched pairs are changed together. '--' = could not be measured." % pct,
           "Current: " + cur,
           "Targets: " + tgt,
           "Failing now: " + ('; '.join(failing) if failing else 'none (all measured targets met)'),
           tbl]
    if levers:
        out.append("Most effective levers for the failing metrics (check the other columns for side effects before using one):")
        out += levers
    out.append("Keep the steps small (about 5-20 %) and follow the design constraints above.")
    return '\n'.join(out)

def sensitivity_hints(netlist, targets, thd_now=None):
    """-> (hint text for the prompt, number of circuit evaluations).  Never raises: on any problem returns ('', 0)."""
    try:
        pct = float(os.getenv('EESIZER_HINT_PCT', '5'))
        with_l = os.getenv('EESIZER_HINT_L', '0') == '1'
        with_thd = os.getenv('EESIZER_HINT_THD', '0') == '1'
        budget = float(os.getenv('EESIZER_HINT_BUDGET_S', '600'))
        factor = 1 + pct / 100.0
        t0 = time.time()
        groups = _hint_groups(netlist)
        jobs = []
        for g in groups:
            lab = '+'.join(g)
            for par in (('W', 'L') if with_l else ('W',)):
                jobs.append((lab, par, _scale_devices(netlist, g, par, factor)))

        def work():
            base = _hint_eval(netlist, with_thd)
            if all(v is None for v in base.values()):
                raise RuntimeError('baseline evaluation failed')
            rows, n = [], 1
            for lab, par, nl in jobs:
                if nl is None or time.time() - t0 > budget:
                    continue
                n += 1
                m = _hint_eval(nl, with_thd)
                d = {k: (m[k] - base[k]) if (m.get(k) is not None and base.get(k) is not None) else None for k in base}
                if all(v is None for v in d.values()):
                    continue                     # simulation failed for this row -> skip it
                rows.append({'label': lab if (par == 'W' and not with_l) else lab + ' ' + par,
                             'role': HINT_ROLES.get(lab, '') if par == 'W' else '', 'group': lab, 'param': par, 'd': d})
            return base, rows, n
        base, rows, n = _in_scratch(work)
        txt = build_hint_text(base, rows, targets, pct, thd_now)
        print(f"[novelty hints] {n} circuit evaluations, {len(rows)} table rows, {time.time() - t0:.1f} s")
        return txt, n
    except Exception as _e:
        print(f"[novelty hints] hint table skipped ({type(_e).__name__}: {_e})")
        return '', 0
