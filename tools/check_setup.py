"""
Quick health check for the patched EEsizer setup.
    python tools/check_setup.py          # packages + ngspice
    python tools/check_setup.py --llm    # also send 2 tiny requests to your LLM provider (costs ~nothing)
"""
import os, sys, tempfile, importlib, pathlib, json

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
ok = True

print(f"Python {sys.version.split()[0]} ({sys.executable})  utf8_mode={sys.flags.utf8_mode}")
for mod in ["numpy", "scipy", "pandas", "matplotlib", "openai", "dotenv", "nbclient", "langchain_core"]:
    try:
        m = importlib.import_module(mod)
        print(f"  [ok] {mod} {getattr(m, '__version__', '')}")
    except Exception as e:
        print(f"  [MISSING] {mod}: {e}   -> pip install -r requirements.txt")
        ok = False

import eesizer_compat as ec
cfg = ec.describe_config()

# ngspice: tiny RC low-pass, AC analysis written with wrdata (the same mechanism the notebooks use)
exe = ec.ngspice_path()
with tempfile.TemporaryDirectory() as d:
    cir = os.path.join(d, "rc.cir")
    dat = os.path.join(d, "rc.dat").replace("\\", "/")
    open(cir, "w").write(f"""rc test
V1 in 0 AC 1
R1 in out 1k
C1 out 0 1n
.control
ac dec 10 1k 10meg
wrdata {dat} out
.endc
.end
""")
    try:
        r = ec.run_ngspice_batch(cir)
        if os.path.exists(dat):
            import numpy as np
            a = np.genfromtxt(dat)
            mag = np.abs(a[:, 1] + 1j * a[:, 2])
            f3 = a[np.argmin(np.abs(mag - 1 / np.sqrt(2))), 0]
            print(f"  [ok] ngspice ran ({exe}); RC -3 dB at {f3/1e3:.0f} kHz (expected ~159 kHz)")
        else:
            ok = False
            print(f"  [FAIL] ngspice ran but produced no data. stdout/stderr:\n{r.stdout[-800:]}\n{r.stderr[-800:]}")
            if exe.lower().endswith("ngspice.exe"):
                print("  -> On Windows use the console binary ngspice_con.exe (set NGSPICE_PATH in .env)")
    except Exception as e:
        ok = False
        print(f"  [FAIL] {e}")

if "--llm" in sys.argv:
    try:
        t = ec.llm_chat('Reply with exactly this JSON and nothing else: {"status": "ok"}', stream=False)
        print("  [ok] chat reply parsed as", ec.parse_json_loose(t))
        tools = [{"type": "function", "function": {"name": "universal_circuit_tool", "description": "circuit simulation tool",
                  "parameters": {"type": "object", "properties": {
                      "simulation_type": {"type": "string", "enum": ["dc", "ac", "transient"]},
                      "analysis_type": {"type": "string", "enum": ["ac_gain", "phase_margin"]},
                      "simulation_tool": {"type": "string", "enum": ["run_ngspice"]}}, "required": []}}}]
        r = ec.llm_tool_call("Simulate the amplifier and give me the ac gain and the phase margin.", tools)
        print("  [ok] tool calls:", [tc.function.arguments for tc in r.choices[0].message.tool_calls])
    except Exception as e:
        ok = False
        print(f"  [FAIL] LLM test: {type(e).__name__}: {e}")

print("\nALL GOOD" if ok else "\nSOME CHECKS FAILED (see above)")
sys.exit(0 if ok else 1)
