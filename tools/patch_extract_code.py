"""[2026 patch] extract_code(): always end the extracted netlist with a '.end' line
plus newline (it used to drop the trailing newline, and LLMs sometimes omit .end)."""
import json, glob
OLD = '    cleaned_code = "\\n".join(cleaned_lines)\n    return cleaned_code'
NEW = ('    cleaned_code = "\\n".join(cleaned_lines)\n'
       '    # [2026 patch] make sure the netlist finishes with a ".end" card and a newline\n'
       '    if cleaned_code.strip() and not re.search(r"(?im)^[ \\t]*\\.end[ \\t]*$", cleaned_code):\n'
       '        cleaned_code += "\\n.end"\n'
       '    if cleaned_code and not cleaned_code.endswith("\\n"):\n'
       '        cleaned_code += "\\n"\n'
       '    return cleaned_code')
for p in glob.glob('agent_test_*/*.ipynb'):
    if p.endswith('.executed.ipynb'): continue
    nb = json.load(open(p, encoding='utf-8')); n = 0
    for c in nb['cells']:
        s = ''.join(c['source'])
        if OLD in s and '[2026 patch] make sure the netlist' not in s:
            c['source'] = s.replace(OLD, NEW).splitlines(keepends=True); n += 1
    json.dump(nb, open(p, 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
    print(p, n)
