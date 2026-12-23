"""Repository hygiene gate: private data, unexpected files and broken document links.

Every public file must match an approved path below. Patterns cannot recognise private
prose, so a reviewer still reads the content of approved files.

Uses only the standard library so it can run before anything is installed.
"""

import re
import subprocess
import sys
from pathlib import Path

MAX_BYTES = 200_000
REGULAR_FILE_MODES = {"100644", "100755"}
APPROVED_PATHS = re.compile(
    r"README\.md|\.gitignore|\.gitattributes"
    r"|docs/(?:architecture|data-sources|limitations|scientific-method|validation)\.md"
    r"|tools/check_repo\.py|\.github/workflows/ci\.yml"
    r"|pyproject\.toml|requirements\.(?:in|lock)"
    r"|src/eestifloodrisk/\w+\.py|src/eestifloodrisk/fixtures/synthetic_v1\.json"
    r"|tests/(?:unit|numerical|integration)/test_\w+\.py|tests/integration/expected_demo\.txt"
)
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


def tracked_files(root: Path) -> list[tuple[str, str]]:
    """Return (mode, name) of every entry in the Git index."""
    output = subprocess.run(
        ["git", "ls-files", "--stage", "-z"], cwd=root, check=True, capture_output=True
    ).stdout.decode("utf-8")
    entries = (entry.split("\t", 1) for entry in output.split("\0") if entry)
    return [(details.split(" ")[0], name) for details, name in entries]


def check_file(root: Path, mode: str, name: str) -> list[str]:
    if mode not in REGULAR_FILE_MODES:
        return [f"{name}: links and submodules are not allowed"]
    problems = []
    if not APPROVED_PATHS.fullmatch(name):
        problems.append(f"{name}: path is not on the approved list")
    path = root / name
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
                    problems.append(f"{name}:{number}: broken link")
    return problems


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    files = tracked_files(root)
    if not files:
        print("No tracked files found; refusing to report success.")
        return 1
    problems = [problem for file in files for problem in check_file(root, *file)]
    print("\n".join(problems) if problems else f"Checked {len(files)} files: no problems.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
