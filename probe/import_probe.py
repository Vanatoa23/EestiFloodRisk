"""EF-027 diagnostic 2. Which compiled module stops Python after os.close(1 or 2), without the product?

Run with the Python that has the unchanged product installed. Reports only; judges nothing.
"""

import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CRASH = 0xC0000409
LIST = r"""
import sys
from importlib.machinery import ExtensionFileLoader
before = set(sys.modules)
import eestifloodrisk.cli
for name, module in list(sys.modules.items()):
    loader = getattr(getattr(module, "__spec__", None), "loader", None)
    if name not in before and isinstance(loader, ExtensionFileLoader):
        print(name)
"""
# E. No product: close one descriptor (or none), then import the named modules.
ALONE = r"""
import importlib, os, sys
log = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_APPEND)
if sys.argv[1] != "0":
    os.close(int(sys.argv[1]))
for name in sys.argv[3:]:
    os.write(log, f"importing {name}\n".encode())
    importlib.import_module(name)
os.write(log, f"done, product loaded: {'eestifloodrisk' in sys.modules}\n".encode())
"""
# F. The product with the old setup: the name of the last compiled module that was being loaded.
NAMED = r"""
import os, runpy, sys
log = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_APPEND)
def trace(frame, event, arg):
    if event == "call" and frame.f_code.co_name == "_call_with_frames_removed":
        inner = frame.f_locals.get("args") or (None,)
        name = getattr(getattr(inner[0], "__spec__", inner[0]), "name", None)
        if name:
            os.write(log, f"loading {name}\n".encode())
sys.settrace(trace)
os.close(int(sys.argv[1]))
sys.argv = ["eestifloodrisk", "water-history", "--no-such-option"]
runpy.run_module("eestifloodrisk", run_name="__main__", alter_sys=True)
"""


def run(code, *arguments):
    with tempfile.TemporaryDirectory() as folder:
        log = Path(folder) / "log"
        done = subprocess.run(
            [sys.executable, "-c", code, arguments[0], str(log), *arguments[1:]],
            capture_output=True, timeout=120, check=False,
        )
        lines = log.read_text().splitlines() if log.exists() else ["no log"]
    code = done.returncode & 0xFFFFFFFF
    return code, "CRASH" if code == CRASH else f"exit {code:#x}", lines[-1]


names = subprocess.run(
    [sys.executable, "-c", LIST], capture_output=True, text=True, timeout=120, check=True
).stdout.split()
assert "numpy._core._multiarray_umath" in names, names
print("compiled modules the product loads:", len(names), *names)
jobs = [("E one", (n, name)) for name in names for n in ("0", "1", "2")]
jobs += [("E all in order", (n, *names)) for n in ("0", "1", "2")]
with ThreadPoolExecutor(os.cpu_count()) as pool:
    results = list(pool.map(lambda job: run(ALONE, *job[1]), jobs))
for (part, (closed, *which)), (_, verdict, last) in zip(jobs, results, strict=True):
    what = which[0] if part == "E one" else "all"
    print(f"ROW {part} | closed={closed} | {what} | {verdict} | {last}")
for closed in ("1", "2"):
    _, verdict, last = run(NAMED, closed)
    print(f"ROW F product | closed={closed} | {verdict} | {last}")
crashed = {w[0] for (p, (c, *w)), r in zip(jobs, results, strict=True) if p == "E one" and r[1] == "CRASH"}
print("SUMMARY rows", len(jobs) + 2, "| modules that crash without the product:", sorted(crashed) or "none")
