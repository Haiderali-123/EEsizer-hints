"""[2026 patch] Tolerate LLM-written netlists that lack a '.end' line
(or have '.END', trailing spaces, CRLF). Replaces X.index('.end...') with
_end_idx(X), and X[end_index:] with (X[end_index:] or '.end\\n')."""
import json, re, sys, glob
HELPER = '''# [2026 patch] find the final ".end" card robustly (LLM netlists may omit it)
import re as _re
def _end_idx(s):
    m = None
    for m in _re.finditer(r'(?im)^[ \\t]*\\.end[ \\t]*\\r?$', s):
        pass
    return m.start() if m else len(s)
'''
pat_idx = re.compile(r"(\w+)\.index\('\.end(?:\\n)?'\)")
pat_tail = re.compile(r"(\w+)\[end_index:\]")
for path in sys.argv[1:] or glob.glob('agent_test_*/*.ipynb'):
    nb = json.load(open(path, encoding='utf-8'))
    changed = 0; first = None
    for i, c in enumerate(nb['cells']):
        if c['cell_type'] != 'code': continue
        s = ''.join(c['source'])
        if '_end_idx' in s and 'def _end_idx' in s: first = -1
        n = pat_idx.sub(r"_end_idx(\1)", s)
        n = pat_tail.sub(r"(\1[end_index:] or '.end\\n')", n)
        if n != s:
            if first is None: first = i; n = HELPER + n
            c['source'] = n.splitlines(keepends=True); changed += 1
    json.dump(nb, open(path, 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
    print(path, 'cells changed:', changed)
