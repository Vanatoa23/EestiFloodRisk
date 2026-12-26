"""EF-027 diagnostic, not a product test. It reports what happens; it does not pass or fail anything.

Question: do the 19 red Windows cases of CI run 51933827069 stop in the test's own stream setup, or
is there a product defect? Synthetic data only. Copied into a checkout of the unchanged head.
"""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location("frozen", HERE / "test_occurrence_bounds.py")
frozen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(frozen)

good = frozen.good  # the frozen fixture: a valid synthetic tile and its expected answers
CRASH = 0xC0000409
USAGE = ["--no-such-option"]
ENV = {k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"}
ROWS = []

# A. The frozen setup without the product. The log is opened first, so it never takes descriptor 1 or 2.
ALONE = r"""
import os, sys
log = os.open(sys.argv[3], os.O_WRONLY | os.O_CREAT | os.O_APPEND)
def mark(text): os.write(log, (text + "\n").encode())
mark("started")
for number, name, how in ((1, "stdout", sys.argv[1]), (2, "stderr", sys.argv[2])):
    if how in ("missing", "closed"):
        os.close(number)
    if how == "missing":
        setattr(sys, name, None)
        setattr(sys, "__" + name + "__", None)
mark("setup done")
with open(sys.argv[4], "rb") as file: file.read()
mark("one file opened, read and closed")
with open(sys.argv[4], "rb") as file: file.read()
mark("second file opened, read and closed")
import argparse, runpy
mark("standard modules imported")
other = sys.stderr if sys.argv[1] != "pipe" else sys.stdout
other.write("alive\n"); other.flush()
mark("other stream written")
"""

# B. The frozen setup with the unchanged product. Keeps the last Python line that was started.
TRACE = r"""
import os as _os, sys as _sys
_log = _os.open(_sys.argv.pop(), _os.O_WRONLY | _os.O_CREAT)
_seen = {"product": 0, "deliver": 0}
def _trace(frame, event, arg):
    code = frame.f_code
    name = code.co_filename.replace("\\", "/")
    if "eestifloodrisk/" in name and "/tests/" not in name:
        _seen["product"] = 1
        if code.co_name == "deliver": _seen["deliver"] = 1
    text = f"{'/'.join(name.split('/')[-2:])}:{frame.f_lineno} {code.co_name} ({event})"
    text += f" | product code reached: {_seen['product']} | deliver reached: {_seen['deliver']}"
    _os.lseek(_log, 0, 0)
    _os.write(_log, text[:300].ljust(300).encode("ascii", "replace"))
    return _trace
_sys._getframe().f_trace = _trace
_sys.settrace(_trace)
"""

# C. The setup of amendment A4 for Windows, with and without the product.
A4 = r"""
import os, runpy, sys
for number, name, how in ((1, "stdout", sys.argv[1]), (2, "stderr", sys.argv[2])):
    if how == "missing":
        setattr(sys, name, None)
        setattr(sys, "__" + name + "__", None)
    elif how == "closed":
        os.dup2(os.open(os.devnull, os.O_RDONLY), number)
sys.argv = ["eestifloodrisk", *sys.argv[3:]]
"""
CONTROL = 'other = sys.stdout if sys.argv[1] == "out" else sys.stderr\nother.write("alive\\n")\n'
PRODUCT = 'runpy.run_module("eestifloodrisk", run_name="__main__", alter_sys=True)\n'

SETUPS = [("missing", "pipe"), ("closed", "pipe"), ("pipe", "missing"), ("pipe", "closed")]


def start(code, *arguments):
    done = subprocess.run(
        [sys.executable, "-c", code, *map(str, arguments)],
        env=ENV, capture_output=True, timeout=120, check=False,
    )
    return done.returncode, plain(done.stdout), plain(done.stderr)


def plain(data):
    return data.decode("utf-8", "replace").replace("\r\n", "\n")


def note(part, what, code, verdict, detail=""):
    ROWS.append((part, verdict))
    print(f"ROW {part} | {what} | exit {code & 0xFFFFFFFF:#x} | {verdict} | {detail}")


def judge(code, right):
    return "CRASH" if code & 0xFFFFFFFF == CRASH else "right" if right else "WRONG"


@pytest.mark.parametrize("out, err", SETUPS)
def test_a_setup_without_product(tmp_path, out, err):
    log, some = tmp_path / "log", tmp_path / "some"
    some.write_bytes(b"synthetic")
    code, *texts = start(ALONE, out, err, log, some)
    last = log.read_text().splitlines()[-1]
    right = code == 0 and "alive\n" in texts
    note("A setup only", f"out={out} err={err}", code, judge(code, right), f"last step: {last}")


def wanted(good, out, err, usage):
    """Exit code, stdout and stderr that A3.4 asks for. None: not compared."""
    if usage:
        return 2, "", None if err == "pipe" else ""
    if out == "pipe":
        return 0, good.expected["json"], ""
    return 2, "", frozen.OUTPUT_LINE


def compare(seen, want):
    return all(w is None or s == w for s, w in zip(seen, want, strict=True))


@pytest.mark.parametrize("usage", [False, True], ids=["answer", "usage"])
@pytest.mark.parametrize("out, err", SETUPS)
def test_b_frozen_setup_with_product(tmp_path, good, out, err, usage):
    arguments = ["water-history", *(USAGE if usage else good.arguments("json"))]
    what = f"out={out} err={err} {'usage' if usage else 'answer'}"
    seen = start(frozen.STREAMS, out, err, *arguments)
    note("B product", what, seen[0], judge(seen[0], compare(seen, wanted(good, out, err, usage))))
    log = tmp_path / "log"
    seen = start(TRACE + frozen.STREAMS, out, err, *arguments, log)
    right = compare(seen, wanted(good, out, err, usage))
    note("B traced", what, seen[0], judge(seen[0], right), "last line: " + log.read_text().strip())


@pytest.mark.parametrize("out, err", SETUPS)
def test_c_new_setup(good, out, err):
    code, *texts = start(A4 + CONTROL, out, err, "out" if out == "pipe" else "err")
    want = ["alive\n", ""] if out == "pipe" else ["", "alive\n"]
    note("C control", f"out={out} err={err}", code, judge(code, (code, texts) == (0, want)))
    for usage in (False, True):
        arguments = ["water-history", *(USAGE if usage else good.arguments("json"))]
        seen = start(A4 + PRODUCT, out, err, *arguments)
        right = compare(seen, wanted(good, out, err, usage))
        what = f"out={out} err={err} {'usage' if usage else 'answer'}"
        note("C product", what, seen[0], judge(seen[0], right), "" if right else repr(seen)[-300:])


@pytest.mark.skipif(sys.platform != "win32", reason="Windows start without a handle")
@pytest.mark.parametrize("usage", [False, True], ids=["answer", "usage"])
@pytest.mark.parametrize("out, err", [("missing", "file"), ("file", "missing"), ("missing",) * 2])
def test_d_started_by_windows_without_the_stream(tmp_path, good, out, err, usage):
    """The real case: the program gets no handle at all. Nothing is changed inside Python."""
    import msvcrt

    handles, files = {}, {}
    with open(os.devnull, "rb") as nothing:
        os.set_inheritable(nothing.fileno(), True)
        for name, how in (("hStdOutput", out), ("hStdError", err)):
            handles[name] = None
            if how == "file":
                files[name] = open(tmp_path / name, "wb")  # noqa: SIM115
                handles[name] = msvcrt.get_osfhandle(files[name].fileno())
                os.set_handle_inheritable(handles[name], True)
        info = subprocess.STARTUPINFO(
            dwFlags=subprocess.STARTF_USESTDHANDLES,
            hStdInput=msvcrt.get_osfhandle(nothing.fileno()),
            **handles,
        )

        def run(command):
            return subprocess.run(
                command, env=ENV, startupinfo=info, close_fds=False, timeout=120, check=False
            ).returncode

        look = tmp_path / "look"
        check = "import sys; open(sys.argv[1], 'w').write(f'{sys.stdout is None} {sys.stderr is None}')"
        run([sys.executable, "-c", check, str(look)])
        arguments = ["water-history", *(USAGE if usage else good.arguments("json"))]
        code = run([sys.executable, "-m", "eestifloodrisk", *arguments])
        for file in files.values():
            file.close()
    seen = [plain((tmp_path / n).read_bytes()) if n in files else "" for n in handles]
    want = list(wanted(good, "pipe" if out == "file" else out, "pipe" if err == "file" else err, usage))
    if err == "missing":
        want[2] = ""
    right = compare((code, *seen), want)
    real = look.read_text() == f"{out == 'missing'} {err == 'missing'}"
    what = f"out={out} err={err} {'usage' if usage else 'answer'}"
    verdict = judge(code, right) if real else "NOT SET UP"
    note("D real start", what, code, verdict, f"stream is None (out err): {look.read_text()}")


def test_z_summary():
    def count(part, verdict):
        return sum(p.startswith(part) and v == verdict for p, v in ROWS)

    for part in "ABCD":
        kinds = ("right", "CRASH", "WRONG", "NOT SET UP")
        print(f"SUMMARY {part}: " + ", ".join(f"{k} {count(part, k)}" for k in kinds))
