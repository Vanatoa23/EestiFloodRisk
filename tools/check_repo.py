"""Repository hygiene gate: private data, unexpected files and broken document links.

Uses only the standard library so it can run before anything is installed.
"""

import re
import subprocess
import sys
from pathlib import Path

MAX_BYTES = 200_000
ALLOWED_SUFFIXES = {".md", ".py", ".toml", ".yml", ".json", ".lock", ".txt", ".in", ""}
FORBIDDEN = {
    "email address": re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}"),
    "local user path": re.compile(r"[A-Za-z]:[\\/]+Users[\\/]|/(?:home|Users|c/Users)/\w", re.I),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "access token": re.compile(
        r"gh[pousr]_\w{20,}|github_pat_\w{20,}|sk-[\w-]{20,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}"
    ),
    "assigned secret": re.compile(
        r"(?i)\b(?:api[_-]?key|secret|password|token)\b\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']"
    ),
}
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


def tracked_files(root: Path) -> list[Path]:
    output = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True
    ).stdout.decode("utf-8")
    return [root / name for name in output.split("\0") if name]


def check_file(path: Path, root: Path) -> list[str]:
    name = path.relative_to(root).as_posix()
    problems = []
    if path.suffix.lower() not in ALLOWED_SUFFIXES:
        problems.append(f"{name}: file type is not on the allowed list")
    data = path.read_bytes()
    if len(data) > MAX_BYTES:
        problems.append(f"{name}: {len(data)} bytes is over the {MAX_BYTES} byte limit")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return [*problems, f"{name}: not UTF-8 text"]
    for number, line in enumerate(text.splitlines(), 1):
        for label, pattern in FORBIDDEN.items():
            if pattern.search(line):
                problems.append(f"{name}:{number}: looks like a {label}")
        if path.suffix.lower() == ".md":
            for target in LINK.findall(line):
                if "://" in target or target.startswith("#"):
                    continue
                if not (path.parent / target.split("#")[0]).exists():
                    problems.append(f"{name}:{number}: broken link to {target}")
    return problems


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    files = tracked_files(root)
    if not files:
        print("No tracked files found; refusing to report success.")
        return 1
    problems = [problem for path in files for problem in check_file(path, root)]
    print("\n".join(problems) if problems else f"Checked {len(files)} files: no problems.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
