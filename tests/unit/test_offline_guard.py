"""The rules of the offline guard, with invented events. Nothing here opens a real socket.

A real guard may be active while these tests run. An event sent with sys.audit would reach it
and count as an attempt, so the functions are called directly.
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

TOOL = Path(__file__).parents[2] / "tools" / "offline_guard.py"


def fresh():
    spec = importlib.util.spec_from_file_location("offline_guard_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = fresh()


@pytest.fixture
def folder(tmp_path):
    for name in (guard.ATTEMPTS, guard.CANARY):
        (tmp_path / name).write_bytes(b"")
    return tmp_path


def attempts(folder):
    lines = (folder / guard.ATTEMPTS).read_text(encoding="ascii").splitlines()
    return [json.loads(line) for line in lines]


@pytest.mark.parametrize(
    "event", ["socket.__new__", "socket.connect", "socket.getaddrinfo", "socket.invented"]
)
def test_a_network_event_is_recorded_and_refused(folder, event):
    for _ in range(2):
        with pytest.raises(guard.OfflineViolation):
            guard.refuse(event, str(folder / guard.ATTEMPTS))
    assert attempts(folder) == [{"pid": os.getpid(), "event": event}] * 2


@pytest.mark.parametrize("event", ["socket.gethostname", "open", "subprocess.Popen", "sockets.x"])
def test_other_events_pass(folder, event):
    guard.refuse(event, str(folder / guard.ATTEMPTS))
    assert attempts(folder) == []


@pytest.mark.parametrize("event", ['socket."', "socket.a\nb", "socket.õ"])
def test_a_strange_event_name_cannot_break_the_log(folder, event):
    with pytest.raises(guard.OfflineViolation):
        guard.refuse(event, str(folder / guard.ATTEMPTS))
    assert attempts(folder) == [{"pid": os.getpid(), "event": "socket.?"}]


def test_a_process_ends_when_the_log_cannot_be_written(tmp_path):
    code = (
        "import runpy, sys\n"
        "guard = runpy.run_path(sys.argv[1])\n"
        "try:\n guard['refuse']('socket.invented', sys.argv[2])\n"
        "except BaseException:\n pass\n"
        "print('still here')\n"
    )
    missing = tmp_path / "none" / "attempts.log"
    done = subprocess.run(
        [sys.executable, "-c", code, str(TOOL), str(missing)], capture_output=True, timeout=60
    )
    assert (done.returncode, done.stdout) == (guard.CANNOT_RECORD, b"")


def test_activation_removes_proxies_and_adds_one_hook(folder, monkeypatch):
    module, hooks = fresh(), []
    monkeypatch.setattr(sys, "addaudithook", hooks.append)
    names = ("HTTP_PROXY", "https_proxy", "Ftp_Proxy", "ALL_PROXY", "no_proxy", "PROXY_NOTE")
    monkeypatch.setattr(os, "environ", dict.fromkeys(names, "invented"))
    module.activate(str(folder))
    module.activate("another folder")
    assert os.environ == {"PROXY_NOTE": "invented"}
    (hook,) = hooks
    hook("open", ("a file", "r", 0))
    with pytest.raises(module.OfflineViolation):
        hook("socket.connect", ("a private address",))
    assert attempts(folder) == [{"pid": os.getpid(), "event": "socket.connect"}]


def test_only_the_canary_child_may_use_the_canary_log(folder, monkeypatch):
    module = fresh()
    monkeypatch.setattr(sys, "addaudithook", lambda _: None)
    module.activate(str(folder))
    with pytest.raises(module.OfflineViolation):
        module.use_canary_log()
    assert len(attempts(folder)) == 1
    monkeypatch.setattr(sys, "orig_argv", ["python", "-I", "-c", module.CANARY_CODE])
    module.use_canary_log()
    assert module._log == os.path.join(str(folder), module.CANARY)
    assert len(attempts(folder)) == 1


def test_the_start_line_is_one_import_line_and_names_the_folder(monkeypatch):
    folder = "a 'strange' \"folder\"" + chr(92) + "new\nline õ"
    line = guard.start_line(folder)
    assert line.startswith("import ")
    assert (line.count("\n"), line.isascii()) == (1, True)
    seen = []
    monkeypatch.setitem(sys.modules, guard.MODULE, SimpleNamespace(activate=seen.append))
    exec(line)
    assert seen == [folder]


def test_a_guard_that_cannot_start_ends_the_process():
    code = guard.start_line("x").replace(guard.MODULE, "eefr_no_such_module")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=60)
    assert done.returncode == guard.CANNOT_RECORD


def test_install_and_uninstall(tmp_path, monkeypatch, capsys):
    module, start = tmp_path / "guard.py", tmp_path / "guard.pth"
    monkeypatch.setattr(guard, "_installed_files", lambda: (str(module), str(start)))
    monkeypatch.setattr(sys, "prefix", sys.base_prefix)
    logs = tmp_path / "logs"
    for value in (None, "false"):
        monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
        if value:
            monkeypatch.setenv("GITHUB_ACTIONS", value)
        assert guard.main(["install", str(logs)]) == guard.GATE_FAILED
        assert list(tmp_path.iterdir()) == []
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert guard.main(["install", str(logs)]) == 0
    assert module.read_bytes() == TOOL.read_bytes()
    assert start.read_text(encoding="ascii") == guard.start_line(str(logs))
    assert sorted(path.name for path in logs.iterdir()) == [guard.ATTEMPTS, guard.CANARY]
    assert guard.main(["uninstall"]) == 0
    assert guard.main(["uninstall"]) == 0
    assert (module.exists(), start.exists()) == (False, False)
    capsys.readouterr()


TABLE = """\
Inter-|   Receive                                                |  Transmit
 face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs
    lo:       0       0    0    0    0     0          0         0        0       0    0
"""


def test_names_of_network_interfaces():
    assert guard.interfaces(TABLE) == {"lo"}
    assert guard.interfaces(TABLE + "  eth0:1278328 646\n") == {"lo", "eth0"}
    assert guard.interfaces("") == set()


@pytest.mark.parametrize("arguments", [[], ["run"], ["run", "--"], ["run", "x"], ["install"]])
def test_other_arguments_show_how_to_use_it(arguments, capsys):
    assert guard.main(arguments) == 2
    assert "offline_guard.py run -- COMMAND" in capsys.readouterr().err


# --- run, with an invented guard, canary and list of interfaces ---


@pytest.fixture
def active(folder, monkeypatch):
    """The gate believes that a guard with this log folder is active and that lo stands alone."""
    state = SimpleNamespace(_folder=str(folder), __file__=str(TOOL))
    monkeypatch.setitem(sys.modules, guard.MODULE, state)
    monkeypatch.setattr(guard, "_only_loopback", lambda: True)
    monkeypatch.setattr(guard, "_canary_problem", lambda _: None)
    return state


def gate(code, *arguments):
    return guard.main(["run", "--", "python", "-c", code, *map(str, arguments)])


def test_the_exit_code_of_the_command_is_kept(active):
    assert gate("") == 0
    assert gate("raise SystemExit(5)") == 5


def test_python_means_the_guarded_python(active, tmp_path):
    shown = tmp_path / "shown"
    assert gate("import sys; open(sys.argv[1], 'w').write(sys.executable)", shown) == 0
    assert os.path.samefile(shown.read_text(), sys.executable)


APPEND = "import sys; open(sys.argv[1], 'a').write('{}')"


@pytest.mark.parametrize("name", [guard.ATTEMPTS, guard.CANARY])
def test_a_log_that_changes_fails_the_gate_although_the_command_succeeds(
    active, folder, capsys, name
):
    assert gate(APPEND, folder / name) == guard.GATE_FAILED
    assert capsys.readouterr().err.startswith("STOP: ")


def test_a_log_that_disappears_fails_the_gate(active, folder):
    code = "import os, sys; os.remove(sys.argv[1])"
    assert gate(code, folder / guard.ATTEMPTS) == guard.GATE_FAILED


def never(*_, **__):
    raise AssertionError("the command was started")


@pytest.mark.parametrize("problem", ["missing", "not started", "other version", "old attempt"])
def test_the_command_does_not_start_without_a_working_guard(
    active, folder, monkeypatch, tmp_path, problem
):
    if problem == "missing":
        monkeypatch.delitem(sys.modules, guard.MODULE)
    elif problem == "not started":
        active._folder = None
    elif problem == "other version":
        active.__file__ = str(tmp_path / "other.py")
        Path(active.__file__).write_text("pass")
    else:
        (folder / guard.ATTEMPTS).write_text("{}")
    monkeypatch.setattr(subprocess, "run", never)
    assert gate("") == guard.GATE_FAILED


def test_the_command_does_not_start_if_the_canary_fails(active, monkeypatch, capsys):
    monkeypatch.setattr(guard, "_canary_problem", lambda _: "canary: invented problem.")
    monkeypatch.setattr(subprocess, "run", never)
    assert gate("") == guard.GATE_FAILED
    assert capsys.readouterr().err == "STOP: canary: invented problem.\n"


def test_the_command_does_not_start_in_a_namespace_with_a_network(active, monkeypatch, capsys):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(guard, "_only_loopback", lambda: False)
    monkeypatch.setattr(subprocess, "run", never)
    assert guard.main(["run", "--inside", "--", "python", "-c", ""]) == guard.GATE_FAILED
    assert capsys.readouterr().err == "STOP: this environment is not offline.\n"


def test_outside_a_namespace_the_gate_restarts_or_stops(active, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(guard, "_only_loopback", lambda: False)
    monkeypatch.setattr(os, "getuid", lambda: 1001, raising=False)
    monkeypatch.setattr(os, "getgid", lambda: 1002, raising=False)
    monkeypatch.setenv("GITHUB_ACTIONS", "false")
    monkeypatch.setenv("PATH", "an invented path")
    started = []
    monkeypatch.setattr(os, "execvp", lambda _, command: started.append(command))
    again = [sys.executable, str(TOOL), "run", "--inside", "--", "python", "-c", ""]

    monkeypatch.setattr(subprocess, "run", lambda *_, **__: SimpleNamespace(returncode=0))
    gate("")
    assert started.pop() == ["unshare", "-rn", *again]

    monkeypatch.setattr(subprocess, "run", lambda *_, **__: SimpleNamespace(returncode=1))
    assert gate("") == guard.GATE_FAILED
    assert started == []

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    gate("")
    command = started.pop()
    assert command[:5] == ["sudo", "-n", "--preserve-env", "unshare", "-n"]
    assert {"setpriv", "--reuid=1001", "--regid=1002", "PATH=an invented path"} < set(command)
    assert command[-len(again) :] == again


# --- The canary, with an invented child ---


@pytest.mark.parametrize(
    ("code", "recorded", "passes"),
    [
        (0, ["socket.getaddrinfo", "socket.__new__"], True),
        (1, ["socket.getaddrinfo", "socket.__new__"], False),
        (0, [], False),
        (0, ["socket.getaddrinfo"], False),
        (0, ["socket.getaddrinfo", "socket.__new__", "socket.connect"], False),
        (0, ["socket.__new__", "socket.getaddrinfo"], False),
    ],
)
def test_the_canary_needs_two_refusals_and_exactly_two_events(
    folder, monkeypatch, code, recorded, passes
):
    import socket

    real = socket.socket, socket.getaddrinfo
    monkeypatch.setenv("EEFR_ANYTHING", "invented")
    (folder / guard.CANARY).write_text("left from an earlier run")

    def child(command, env, **_):
        assert command == [sys.executable, "-I", "-c", guard.CANARY_CODE]
        assert "EEFR_ANYTHING" not in env
        assert socket.socket is not real[0]
        assert (folder / guard.CANARY).read_bytes() == b""
        lines = [json.dumps({"pid": 1, "event": event}) + "\n" for event in recorded]
        (folder / guard.CANARY).write_text("".join(lines))
        return SimpleNamespace(returncode=code)

    monkeypatch.setattr(subprocess, "run", child)
    problem = guard._canary_problem(str(folder))
    assert (problem is None) == passes
    assert passes or problem.startswith("canary: ")
    assert (socket.socket, socket.getaddrinfo) == real
    assert attempts(folder) == []
