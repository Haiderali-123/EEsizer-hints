"""
Novelty patch: sensitivity-guided prompting ("hint table") for EEsizer.

    python tools/patch_hints.py                                   # gemini_2.0.ipynb -> gemini_hint.ipynb
    python tools/patch_hints.py SRC.ipynb DST.ipynb

Reads the (already compatibility-patched) baseline notebook, writes a NEW notebook; the baseline is never modified.
All edits are exact text replacements and the script stops with an error if a target text is missing, so this file is
also the precise list of what differs between gemini_2.0.ipynb and gemini_hint.ipynb:

 1. a new code cell (source: tools/hints_cell.py) in front of the cell that defines optimization():
    sensitivity_hints() = +5 % W perturbation runs of the current netlist with ngspice -> text table;
 2. optimization(): before every LLM resize the table is computed for the current netlist and inserted into the
    "optimising" prompt and the "sizing" prompt (the 3 LLM calls per iteration are unchanged -> zero extra LLM calls);
 3. optimization(): per-iteration number of extra circuit evaluations and seconds are logged;
 4. the CSV goes to output/90nm/g2_o3_hints.csv (hints on) / g2_o3_nohints.csv (EESIZER_HINTS=0) with the same columns
    plus  hints, hint_sims, hint_time_s;   the baseline g2_o3.csv is not touched;
 5. the plot cell reads that CSV and saves railtorail_subplots_hints.(png|pdf).
Switch:  EESIZER_HINTS=1 (default) / 0.
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'agent_test_gemini', 'gemini_2.0.ipynb')
DST = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, 'agent_test_gemini', 'gemini_hint.ipynb')
MARK = '[novelty hints]'


def src(c): return ''.join(c['source'])
def setsrc(c, s): c['source'] = s.splitlines(True)
def rep(s, old, new, count=1):
    assert s.count(old) >= 1, f'patch target not found:\n{old}'
    return s.replace(old, new, count)


def code_cell(text):
    return {'cell_type': 'code', 'execution_count': None, 'metadata': {}, 'outputs': [], 'source': text.splitlines(True)}


def md_cell(text):
    return {'cell_type': 'markdown', 'metadata': {}, 'source': text.splitlines(True)}


INTRO = """# EEsizer + sensitivity-guided prompting (novelty)
Same notebook as `gemini_2.0.ipynb`, plus a **hint table**: before each LLM resize, ngspice re-simulates the current netlist
with W of each transistor group made +5 % larger and measures how every metric changes. The table is added to the sizing
prompts, so the LLM sees which transistors move which metric. No extra LLM calls, only extra ngspice runs.
`EESIZER_HINTS=1` (default) uses the table, `EESIZER_HINTS=0` runs the plain loop. Results go to `output/90nm/g2_o3_hints.csv`.
See `HINTS_README.md`."""

HINT_MD = "## Novelty: sensitivity-guided prompting (hint table)\nRun this cell once before the optimisation cell. Settings: environment variables `EESIZER_HINTS`, `EESIZER_HINT_PCT`, `EESIZER_HINT_MAX_GROUPS`, `EESIZER_HINT_GROUPS`, `EESIZER_HINT_L`, `EESIZER_HINT_THD` (see HINTS_README.md)."

LISTS_ADD = """    icmr_output_list = []
    hint_time_list = []   # [novelty hints] seconds spent on the hint table before each iteration
    hint_sims_list = []   # [novelty hints] circuit evaluations (each = 5 small ngspice runs) behind each table
    print(f"[novelty hints] hint table {'ENABLED' if hints_enabled() else 'DISABLED'} -> {hint_csv_path()}")
    with open('output/90nm/hint_log.txt', 'a', encoding='utf-8') as _f:
        _f.write(f"##### new attempt ({time.strftime('%Y-%m-%d %H:%M:%S')}), hints {'on' if hints_enabled() else 'off'} #####\\n")
"""

HINT_BLOCK = """        print(f"----------------------iter = {iteration}-----------------------------")
        # [novelty hints] sensitivity table for the CURRENT netlist (extra ngspice runs only, no LLM call)
        hint_text, _hn, _ht0 = '', 0, time.time()
        if hints_enabled():
            hint_text, _hn = sensitivity_hints(
                opti_netlist,
                {'gain': gain_target, 'ubw': unity_bandwidth_target, 'pm': phase_margin_target, 'power': pr_target,
                 'cmrr': cmrr_target, 'offset': input_offset_target, 'swing': output_swing_target,
                 'icmr': icmr_target, 'thd': thd_target},
                thd_output if thd_output is not None else Thd_init)
            print(hint_text)
            with open('output/90nm/hint_log.txt', 'a', encoding='utf-8') as _f:
                _f.write(f"===== iteration {iteration} =====\\n{hint_text}\\n\\n")
        hint_time_list.append(round(time.time() - _ht0, 2))
        hint_sims_list.append(_hn)
"""

CSV_NEW = """    # [novelty hints] own CSV (never the baseline g2_o3.csv), same columns + hints, hint_sims, hint_time_s
    _csv = hint_csv_path()
    file_empty = not os.path.exists(_csv) or os.stat(_csv).st_size == 0
    with open(_csv, 'a', newline='') as csvfile:
        fieldnames = ['iteration', 'gain_output', 'tr_gain_output', 'output_swing_output', 'input_offset_output',  'icmr_output', 'ubw_output', 'pm_output', 'pr_output', 'cmrr_output', 'thd_output', 'hints', 'hint_sims', 'hint_time_s']
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        if file_empty:
            writer.writeheader()
        _hf = int(hints_enabled())
        writer.writerow({'iteration': 0, 'gain_output': Gain_init,'tr_gain_output': Tran_Gain_init, 'output_swing_output': OW_init, 'input_offset_output': Offset_init, 'icmr_output': ICMR_init, 'ubw_output': UBw_init, 'pm_output': Pm_init, 'pr_output':Power_init, 'cmrr_output': CMRR_init, 'thd_output': Thd_init, 'hints': _hf, 'hint_sims': 0, 'hint_time_s': 0})
        for i in range(len(gain_output_list)):
            writer.writerow({'iteration': i+1, 'gain_output': gain_output_list[i], 'tr_gain_output': tr_gain_output_list[i], 'output_swing_output': ow_output_list[i], 'input_offset_output': offset_output_list[i], 'icmr_output': icmr_output_list[i], 'ubw_output': ubw_output_list[i], 'pm_output': pm_output_list[i], 'pr_output': pr_output_list[i], 'cmrr_output': cmrr_output_list[i], 'thd_output': thd_output_list[i], 'hints': _hf, 'hint_sims': hint_sims_list[i] if i < len(hint_sims_list) else 0, 'hint_time_s': hint_time_list[i] if i < len(hint_time_list) else 0})
    print(f"[novelty hints] wrote {_csv}; extra time for hint tables this attempt: {sum(hint_time_list):.1f} s over {len(hint_time_list)} iterations")

"""


def patch():
    nb = json.load(open(SRC, encoding='utf-8'))
    cells = nb['cells']
    if any(MARK in src(c) for c in cells):
        sys.exit('source notebook already contains the novelty patch')
    n_opt = [i for i, c in enumerate(cells) if c['cell_type'] == 'code' and 'def optimization(' in src(c)]
    assert len(n_opt) == 1, 'optimization() cell not found'
    i_opt = n_opt[0]

    # ---- optimization() -------------------------------------------------------------------------------------
    s = src(cells[i_opt])
    s = rep(s, "    icmr_output_list = []\n", LISTS_ADD)
    s = rep(s, '        print(f"----------------------iter = {iteration}-----------------------------")\n', HINT_BLOCK)
    s = rep(s, "            Observation:{analysis}\n            Previous:{previous_results}\n",
               "            Observation:{analysis}\n            Previous:{previous_results}\n            {hint_text}\n")
    s = rep(s, "        Netlist: {opti_netlist}\n        Please follow the instructions to update parameters in netlist:{optimising} \n",
               "        Netlist: {opti_netlist}\n        {hint_text}\n        Please follow the instructions to update parameters in netlist:{optimising} \n")
    s = rep(s, "        modified = make_chat_completion_request(sizing_prompt)\n",
               "        with open('output/90nm/hints_last_sizing_prompt.txt', 'w', encoding='utf-8') as _f:  # [novelty hints] audit copy\n"
               "            _f.write(sizing_prompt)\n"
               "        modified = make_chat_completion_request(sizing_prompt)\n")
    a = s.index("    # save the value in file\n") if "    # save the value in file\n" in s else None
    assert a is not None
    b = s.index("    return {'converged': converged,")
    s = s[:a] + "    # save the value in file\n" + CSV_NEW + s[b:]
    setsrc(cells[i_opt], s)

    # ---- plot cell --------------------------------------------------------------------------------------------
    n_plot = [i for i, c in enumerate(cells) if c['cell_type'] == 'code' and "pd.read_csv('output/90nm/g2_o3.csv')" in src(c)]
    assert len(n_plot) == 1, 'plot cell not found'
    p = src(cells[n_plot[0]])
    p = rep(p, "pd.read_csv('output/90nm/g2_o3.csv')", "pd.read_csv(hint_csv_path())  # [novelty hints]")
    p = rep(p, "plt.savefig('railtorail_subplots_4x2.pdf', format='pdf', bbox_inches='tight')",
               "_tag = 'hints' if hints_enabled() else 'nohints'  # [novelty hints]\nplt.savefig(f'railtorail_subplots_{_tag}.pdf', format='pdf', bbox_inches='tight')")
    p = rep(p, "plt.savefig('railtorail_subplots_4x2.png', dpi=300, bbox_inches='tight')", "plt.savefig(f'railtorail_subplots_{_tag}.png', dpi=300, bbox_inches='tight')")
    p = rep(p, "print('saved:', os.path.abspath('railtorail_subplots_4x2.png'), 'and', os.path.abspath('railtorail_subplots_4x2.pdf'))",
               "print('saved:', os.path.abspath(f'railtorail_subplots_{_tag}.png'), 'and', os.path.abspath(f'railtorail_subplots_{_tag}.pdf'))")
    setsrc(cells[n_plot[0]], p)

    # ---- new cells --------------------------------------------------------------------------------------------
    hint_src = open(os.path.join(HERE, 'hints_cell.py'), encoding='utf-8').read().rstrip() + '\n'
    cells[i_opt:i_opt] = [md_cell(HINT_MD), code_cell(hint_src)]
    cells.insert(0, md_cell(INTRO))
    json.dump(nb, open(DST, 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
    print(f'written {DST}')


if __name__ == '__main__':
    patch()
