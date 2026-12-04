"""
[2026 patch] Fixes for 'swing / input range / offset flat across iterations' (gemini_2.0.ipynb, agent_gpt_openai.ipynb).

1. optimization(): measured values are reset to None at the start of every iteration (they used to carry over,
   so a spec the LLM left out of its tool plan was measured once and then frozen).
2. The tool plan is completed (all three simulations, run_ngspice, every metric the CSV/plot needs), for the
   initial circuit and for every iteration, so iteration 0 and iteration N are measured the same way.
3. The simulation (.control) blocks of the reference netlist are re-attached to every LLM-written netlist.
4. run_ngspice() deletes the .dat files it is about to write, so a failed simulation can never be read as a stale result.
5. Each measurement in the loop is wrapped (one failing measurement -> None for that iteration, run continues).
6. Plot cell: shaded target bands are taken from the notebook's own targets (were hard-coded for a 1.8 V design).
Run:  python tools/patch_stale_measure.py <notebook.ipynb> [...]     (idempotent)
"""
import json, re, sys

MARK = "[2026 patch stale]"

HELPERS = '''
# [2026 patch stale] helpers: complete the tool plan, keep the simulation blocks, avoid stale data files
_SIM_STEPS = ['dc_simulation', 'ac_simulation', 'transient_simulation']
_CORE_METRICS = ['ac_gain', 'output_swing', 'offset', 'icmr', 'tran_gain', 'unity_bandwidth', 'phase_margin', 'power']
_LAST_METRICS = ['thd_input_range', 'cmrr_tran']   # these two change the simulation settings, so they go last
def complete_tool_plan(tool_chain):
    """Same plan the LLM chose + everything it left out, so every metric is measured every time."""
    names = [c['name'] for c in tool_chain['tool_calls']]
    low = [n.lower() for n in names]
    sims = [n for n in names if n.lower() in _SIM_STEPS] + [s for s in _SIM_STEPS if s not in low]
    mid = [n for n in names if n.lower() not in _SIM_STEPS + ['run_ngspice'] + _LAST_METRICS]
    mid += [m for m in _CORE_METRICS if m not in [x.lower() for x in mid]]
    last = [n for n in names if n.lower() in _LAST_METRICS]
    last += [m for m in _LAST_METRICS if m not in [x.lower() for x in last]]
    return {'tool_calls': [{'name': n} for n in sims + ['run_ngspice'] + mid + last]}

def _enforce_sim_blocks(netlist, reference):
    """Put the reference netlist's .control ... .endc simulation blocks into an LLM-written netlist
    (the LLM may drop or alter them, which would leave the .dat files stale)."""
    blocks = re.findall(r'\\.control.*?\\.endc', reference, flags=re.DOTALL | re.IGNORECASE)
    if not blocks:
        return netlist
    body = re.sub(r'\\.control.*?\\.endc', '', netlist, flags=re.DOTALL | re.IGNORECASE)
    idx = _end_idx(body)
    return body[:idx] + "\\n".join(blocks) + "\\n" + (body[idx:] or '.end\\n')

'''

STALE_RM = '''    # [2026 patch stale] never read a stale result: delete the data files this netlist is about to write
    for _p in re.findall(r'wrdata\\s+(\\S+\\.dat)', circuit):
        try:
            os.remove(_p)
        except OSError:
            pass
'''

RESET = '''        # [2026 patch stale] forget the previous iteration's numbers: every value below is measured on THIS netlist
        gain_output = tr_gain_output = dc_gain_output = bw_output = ubw_output = ow_output = None
        pm_output = cmrr_output = pr_output = thd_output = offset_output = icmr_output = None
        cmrr_max = None
        opti_netlist = _enforce_sim_blocks(extract_code(modified_output), sim_netlist)
        print(opti_netlist)
'''

PLOT_NEW = '''# [2026 patch stale] shaded target bands come from THIS notebook's own targets (the originals were hard-coded for a 1.8 V design)
def _tg(name, default):
    v = globals().get(name)
    x = extract_number(v) if v is not None else None
    return default if x is None else x
_gain_t = _tg('ac_gain_target', 65)
_trg_t = _tg('transient_gain_target', _gain_t)
_ubw_t = _tg('unity_bandwidth_target', 1e7)
_pm_t = _tg('phase_margin_target', 50)
_pw_t = _tg('power_target', 0.01)
_cmrr_t = _tg('cmrr_target', 100)
_ow_t = _tg('output_swing_target', 1.2)
_thd_t = -abs(_tg('thd_target', 26))
_off_t = _tg('input_offset_target', 0.001)
_icmr_t = _tg('input_common_mode_range_target', 1.2)
_ubw_db = 20 * np.log10(_ubw_t)
_vtop = 1.4   # supply is 1.2 V
print(f"target bands drawn: gain>={_gain_t}, ubw>={_ubw_t}, pm>={_pm_t}, power<={_pw_t}, cmrr>={_cmrr_t}, swing>={_ow_t}, thd<={_thd_t}, offset<={_off_t}, icmr>={_icmr_t}")

# Plot each metric in a subplot
plot_subplot(axes[1, 0], 'iteration', 'pm_output', 'Iterations', 'Phase Margin (°)', -5, 150, fill_range=(_pm_t, 150), fill_label='Target Range')
plot_subplot(axes[0, 1], 'iteration', 'bw_output_dB', 'Iterations', 'UGBW (dB)', 90, max(_ubw_db + 30, 170), fill_range=(_ubw_db, max(_ubw_db + 30, 170)), fill_label='Target Range')
plot_subplot(axes[0, 0], 'iteration', 'tr_gain_output', 'Iterations', 'Gain (dB)', -30, 90, fill_range=(_trg_t, 90), fill_label='Target Range')
plot_subplot(axes[1, 1], 'iteration', 'pr_output', 'Iterations', 'Power (W)', -0.0005, max(0.015, 1.3 * _pw_t), fill_range=(-0.0005, _pw_t), fill_label='Target Range')
plot_subplot(axes[3, 0], 'iteration', 'cmrr_output', 'Iterations', 'CMRR (dB)', 40, 160, fill_range=(_cmrr_t * 0.95, 160), fill_label='Target Range')
plot_subplot(axes[2, 0], 'iteration', 'output_swing_output', 'Iterations', 'Output Swing (V)', 0, _vtop, fill_range=(_ow_t * 0.95, _vtop), fill_label='Target Range')
plot_subplot(axes[3, 1], 'iteration', 'thd_output', 'Iterations', 'THD (dB)', -60, 0, fill_range=(-60, _thd_t), fill_label='Target Range')
plot_subplot(axes[2, 1], 'iteration', 'input_offset_output', 'Iterations', 'Offset (V)', -0.1, 2, fill_range=(-0.1, _off_t), fill_label='Target Range')
plot_subplot(axes[4, 0], 'iteration', 'icmr_output', 'Iterations', 'Input Range', 0, _vtop, fill_range=(_icmr_t * 0.95, _vtop), fill_label='Target Range')
'''

def src(c): return ''.join(c['source'])
def setsrc(c, s):
    c['source'] = s.splitlines(True)

def patch(path):
    nb = json.load(open(path))
    done = []
    for c in nb['cells']:
        if c['cell_type'] != 'code': continue
        s = src(c)
        if MARK in s:
            continue
        if 'def run_ngspice(circuit, filename):' in s and 'def tool_calling' in s:
            s = s.replace("    output_file = 'output/op.txt'\n    with open(f'output/{filename}.cir', 'w') as f:",
                          "    output_file = 'output/op.txt'\n" + STALE_RM + "    with open(f'output/{filename}.cir', 'w') as f:", 1)
            s = s.replace("def tool_calling(tool_chain):", HELPERS.lstrip('\n') + "def tool_calling(tool_chain):", 1)
            s = s.replace("    for tool_call in tool_chain['tool_calls']:", "    for tool_call in complete_tool_plan(tool_chain)['tool_calls']:  # [2026 patch stale]", 1)
            assert 'complete_tool_plan(tool_chain)' in s and 'wrdata\\s+' in s
            done.append('helpers+run_ngspice+tool_calling')
        elif 'def optimization(' in s:
            a = s.index("        for tool_call in tools['tool_calls']:\n")
            b = s.index("        #print(vgscheck)")
            body = s[a:b]
            # drop the original per-tool netlist re-extraction (now done once per iteration)
            body = body.replace("            opti_netlist = extract_code(modified_output)\n            print(opti_netlist)\n\n", "", 1)
            first = body.index("            if tool_call['name'].lower() ==")
            dispatch = body[first:].rstrip() + "\n"
            dispatch = ''.join(('    ' + l if l.strip() else l) for l in dispatch.splitlines(True))
            new = (RESET +
                   "        for tool_call in complete_tool_plan(tools)['tool_calls']:  # [2026 patch stale]\n"
                   "            try:\n" + dispatch +
                   "            except Exception as _e:\n"
                   "                print(f\"[2026 patch stale] {tool_call['name']} failed on this netlist ({type(_e).__name__}: {_e}); value left empty for this iteration\")\n\n")
            s = s[:a] + new + s[b:]
            # vgscheck must exist even if the first run_ngspice step fails
            s = s.replace("    opti_output = None\n    opti_netlist = sim_netlist\n",
                          "    opti_output = None\n    cmrr_max = None  # [2026 patch stale]\n    vgscheck = 'vgs-vth check unavailable'  # [2026 patch stale]\n    opti_netlist = sim_netlist\n", 1)
            assert 'cmrr_max = None  # [2026 patch stale]' in s
            done.append('optimization')
        elif "df = pd.read_csv('output/90nm/g2_o3.csv')" in s:
            a = s.index("# Plot each metric in a subplot")
            b = s.index("labels = ['(a)'")
            s = s[:a] + PLOT_NEW + "\n" + s[b:]
            done.append('plot')
        else:
            continue
        setsrc(c, s)
    json.dump(nb, open(path, 'w'), indent=1, ensure_ascii=False)
    open(path, 'a').write("\n")
    print(path, done)

for p in sys.argv[1:]:
    patch(p)
