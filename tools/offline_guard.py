"""Offline gate: every guarded Python process refuses and records any use of the network.

    python tools/offline_guard.py install DIR      switch the guard on; logs go to DIR
    python tools/offline_guard.py run -- COMMAND   check that the guard works, then run COMMAND
    python tools/offline_guard.py uninstall        switch the guard off

"install" copies this file into site-packages, with a .pth file that Python runs at every start,
also with -I, with -E or with an empty environment. On Linux "run" also needs a network namespace
with only the loopback interface. Windows has no such second layer.

Not covered: python -S, another Python, and programs that are not Python. Tests may therefore
start only sys.executable without -S, and local git.

Exit code 3 means that the gate failed. Otherwise "run" gives the exit code of COMMAND.
"""

import os
import sys

MODULE = "eefr_offline_guard"
ATTEMPTS, CANARY = "attempts.log", "canary.log"
GATE_FAILED = 3
CANNOT_RECORD = 97
PROXIES = {"http_proxy", "https_proxy", "ftp_proxy", "all_proxy", "no_proxy"}
CANARY_CODE = f"import {MODULE}; {MODULE}.canary_child()"
CANARY_EVENTS = ["socket.getaddrinfo", "socket.__new__"]
# Reserved for documentation and tests (RFC 2606 and RFC 5737), so they lead nowhere.
CANARY_NAME, CANARY_ADDRESS = "canary.invalid", "192.0.2.1"

_folder = None  # set once in each guarded process
_log = None


class OfflineViolation(RuntimeError):  # noqa: N818 (the contract names it)
    """A program tried to use the network."""


# --- In every guarded process. This part never imports socket. ---


def activate(folder: str) -> None:
    global _folder, _log
    if _folder is not None:
        return
    for name in [name for name in os.environ if name.lower() in PROXIES]:
        del os.environ[name]
    _folder, _log = folder, os.path.join(folder, ATTEMPTS)
    sys.addaudithook(lambda event, _arguments: refuse(event, _log))


def refuse(event: str, log: str) -> None:
    """Stop a network event before it happens. The log decides, also if the error is caught."""
    if event.startswith("socket.") and event != "socket.gethostname":
        _record(event, log)
        raise OfflineViolation(f"The network is switched off here: {event}.")


# The functions are bound here, so that a test which replaces them in os cannot break the log.
def _record(event, log, *, opened=os.open, write=os.write, close=os.close, leave=os._exit) -> None:
    try:
        shown = event if event.isascii() and event.replace(".", "_").isidentifier() else "socket.?"
        line = f'{{"pid": {os.getpid()}, "event": "{shown}"}}\n'.encode("ascii")
        file = opened(log, os.O_WRONLY | os.O_APPEND)  # a missing log is a failure
        written = write(file, line)
        close(file)
        if written != len(line):
            leave(CANNOT_RECORD)
    except BaseException:
        leave(CANNOT_RECORD)


def use_canary_log() -> None:
    """Record this process apart from the attempts. Only the canary child may ask for it."""
    global _log
    if sys.orig_argv[1:] != ["-I", "-c", CANARY_CODE]:
        refuse("socket.canary_log_misused", _log)
    _log = os.path.join(_folder, CANARY)


def canary_child() -> None:
    """Exit code 0 only if both attempts were refused by the guard."""
    use_canary_log()
    import socket

    refused = 0
    for attempt in (
        lambda: socket.getaddrinfo(CANARY_NAME, 80),
        lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).close(),  # for CANARY_ADDRESS
    ):
        try:
            attempt()
        except OfflineViolation:
            refused += 1
        except OSError:  # reached the operating system, so the guard did not work
            pass
    sys.exit(0 if refused == len(CANARY_EVENTS) else 1)


# --- The commands. ---


def _stop(reason: str) -> int:
    print(f"STOP: {reason}", file=sys.stderr, flush=True)
    return GATE_FAILED


def _installed_files() -> tuple[str, str]:
    import sysconfig

    folder = sysconfig.get_path("purelib")
    return os.path.join(folder, f"{MODULE}.py"), os.path.join(folder, f"{MODULE}.pth")


def _read(path: str) -> bytes:
    with open(path, "rb") as file:
        return file.read()


def _write(path: str, data: bytes) -> None:
    with open(path, "wb") as file:
        file.write(data)


def start_line(folder: str) -> str:
    """The .pth line. A guard that cannot start ends the process: Python alone would go on."""
    code = (
        f"try:\n import {MODULE}\n {MODULE}.activate({folder!a})\n"
        f"except BaseException:\n os._exit({CANNOT_RECORD})"
    )
    return f"import os; exec({code!a})\n"


def install(folder: str) -> int:
    if sys.prefix == sys.base_prefix and os.environ.get("GITHUB_ACTIONS") != "true":
        return _stop("the guard is installed only in a virtual environment.")
    folder = os.path.abspath(folder)
    os.makedirs(folder, exist_ok=True)
    for name in (ATTEMPTS, CANARY):
        _write(os.path.join(folder, name), b"")
    module, start = _installed_files()
    _write(module, _read(os.path.abspath(__file__)))
    _write(start, start_line(folder).encode("ascii"))
    print("The offline guard is on for every start of this Python.")
    return 0


def uninstall() -> int:
    module, start = _installed_files()
    for path in (start, module):  # the start file first: without the module it ends every process
        if os.path.exists(path):
            os.remove(path)
    print("The offline guard is off.")
    return 0


def interfaces(table: str) -> set[str]:
    """The names in the text of /proc/net/dev. Its two heading lines have no colon."""
    return {line.split(":")[0].strip() for line in table.splitlines() if ":" in line}


def _only_loopback() -> bool:
    return interfaces(_read("/proc/net/dev").decode("utf-8")) == {"lo"}


def events(log: str) -> list[str]:
    import json

    return [json.loads(line)["event"] for line in _read(log).splitlines()]


def _not_ready() -> str | None:
    """Why the guard of this process cannot be trusted, if so."""
    active = sys.modules.get(MODULE)
    if active is None or active._folder is None:
        return "the offline guard is not active in this process."
    if _read(active.__file__) != _read(os.path.abspath(__file__)):
        return "the installed offline guard is not this version."
    if _read(os.path.join(active._folder, ATTEMPTS)):
        return "the log already holds a network attempt."
    return None


def _restart_without_network(command: list[str]) -> int:
    """Replace this process by the same command in a new network namespace."""
    import subprocess

    again = [sys.executable, os.path.abspath(__file__), "run", "--inside", "--", *command]
    if subprocess.run(["unshare", "-rn", "true"], capture_output=True).returncode == 0:
        prefix = ["unshare", "-rn"]
    elif os.environ.get("GITHUB_ACTIONS") == "true":
        # sudo is needed only to make the namespace. It drops these variables, so give them again.
        kept = [
            f"{k}={os.environ[k]}" for k in ("PATH", "LD_LIBRARY_PATH", "HOME") if k in os.environ
        ]
        prefix = ["sudo", "-n", "--preserve-env", "unshare", "-n", "setpriv"]
        prefix += [f"--reuid={os.getuid()}", f"--regid={os.getgid()}", "--clear-groups"]
        prefix += ["--no-new-privs", "env", *kept]
    else:
        return _stop("a namespace without network cannot be made here.")
    sys.stdout.flush()
    os.execvp(prefix[0], [*prefix, *again])


def _canary_problem(folder: str) -> str | None:
    """Try the guard in a child process that shares nothing with this one but the installation."""
    import socket
    import subprocess

    log = os.path.join(folder, CANARY)
    _write(log, b"")
    environment = {
        k: v for k, v in os.environ.items() if not k.upper().startswith(("EEFR", "PYTHON"))
    }
    saved = socket.socket, socket.getaddrinfo
    socket.socket = socket.getaddrinfo = lambda *_, **__: None  # as a test might do
    try:
        child = [sys.executable, "-I", "-c", CANARY_CODE]
        done = subprocess.run(child, env=environment, capture_output=True, timeout=60)
    finally:
        socket.socket, socket.getaddrinfo = saved
    if done.returncode != 0:
        return "canary: a child process was not stopped by the guard."
    if events(log) != CANARY_EVENTS:
        return "canary: the guard did not record exactly the two expected events."
    return None


def run(command: list[str], inside: bool) -> int:
    import subprocess

    problem = _not_ready()
    if problem:
        return _stop(problem)
    layer = "Python guard only"
    if sys.platform == "linux":
        if not inside and not _only_loopback():
            return _restart_without_network(command)
        if not _only_loopback():
            return _stop("this environment is not offline.")
        layer = "network namespace with only lo, and Python guard"
    folder = sys.modules[MODULE]._folder
    problem = _canary_problem(folder)
    if problem:
        return _stop(problem)
    canary = _read(os.path.join(folder, CANARY))
    print(f"Offline gate: {layer}. The canary was stopped.", flush=True)
    if command[0] in ("python", "python3"):  # another Python on the path would not be guarded
        command = [sys.executable, *command[1:]]
    code = subprocess.run(command).returncode
    if _read(os.path.join(folder, ATTEMPTS)):
        return _stop("the command tried to use the network.")
    if _read(os.path.join(folder, CANARY)) != canary:
        return _stop("canary: its log changed while the command ran.")
    print("Offline gate: no network attempt was recorded.", flush=True)
    return code


def _run_or_stop(command: list[str], inside: bool) -> int:
    from subprocess import SubprocessError

    try:
        return run(command, inside)
    except (OSError, ValueError, SubprocessError) as error:  # such as a deleted log
        return _stop(f"the gate could not finish ({type(error).__name__}).")


def main(arguments: list[str]) -> int:
    match arguments:
        case ["install", folder]:
            return install(folder)
        case ["uninstall"]:
            return uninstall()
        case ["run", "--", *command] if command:
            return _run_or_stop(command, inside=False)
        case ["run", "--inside", "--", *command] if command:
            return _run_or_stop(command, inside=True)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
