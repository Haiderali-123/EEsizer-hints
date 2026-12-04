"""
Run a notebook headlessly (same as "Run All" in VS Code / Jupyter) and save the executed copy.

    python tools/run_notebook.py agent_test_gpt/agent_gpt_openai.ipynb
    python tools/run_notebook.py agent_test_gpt/agent_gpt_openai.ipynb --mock --iters 2

--mock   : use the offline fake LLM (no API key, no cost) to check ngspice + the pipeline
--iters N: limit the optimisation loop to N iterations (EESIZER_MAX_ITER)
The executed notebook is written next to the original as <name>.executed.ipynb
"""
import argparse, os, pathlib, sys, time
import nbformat
from nbclient import NotebookClient

ap = argparse.ArgumentParser()
ap.add_argument("notebook")
ap.add_argument("--mock", action="store_true")
ap.add_argument("--iters", type=int)
ap.add_argument("--runs", type=int)
ap.add_argument("--timeout", type=int, default=3600, help="per-cell timeout (s)")
a = ap.parse_args()

if a.mock:
    os.environ["LLM_PROVIDER"] = "mock"
if a.iters:
    os.environ["EESIZER_MAX_ITER"] = str(a.iters)
if a.runs:
    os.environ["EESIZER_NUM_RUNS"] = str(a.runs)
os.environ.setdefault("MPLBACKEND", "Agg")
os.environ.setdefault("PYTHONUTF8", "1")

p = pathlib.Path(a.notebook).resolve()
nb = nbformat.read(p, as_version=4)
client = NotebookClient(nb, timeout=a.timeout, kernel_name="python3",
                        resources={"metadata": {"path": str(p.parent)}})
t0 = time.time()
out = p.with_name(p.stem + ".executed.ipynb")
try:
    client.execute()
    status = "OK"
except Exception as e:
    status = f"FAILED: {type(e).__name__}: {str(e)[-1500:]}"
finally:
    nbformat.write(nb, out)
print(f"{status}\nexecuted notebook: {out}\nelapsed: {time.time()-t0:.1f} s")
sys.exit(0 if status == "OK" else 1)
