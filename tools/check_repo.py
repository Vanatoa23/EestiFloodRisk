"""Repository hygiene gate: private data, unexpected files and broken document links.

Everything is read from the Git index, never from the working directory, so in a clean
checkout the result describes exactly the checked-out commit.

Every public file must match an approved path below. Patterns cannot recognise private
prose, so a reviewer still reads the content of approved files. Only inline Markdown links
to files are resolved; reference-style links and section anchors are not checked.

Uses only the standard library so it can run before anything is installed.
"""

import posixpath
import re
import subprocess
import sys
from pathlib import Path

MAX_BYTES = 200_000
REGULAR_FILE_MODES = {"100644", "100755"}
APPROVED_PATHS = re.compile(
    r"README\.md|\.gitignore|\.gitattributes"
    r"|docs/(?:architecture|data-sources|limitations|scientific-method|validation)\.md"
    r"|tools/(?:check_repo|offline_guard)\.py|\.github/workflows/ci\.yml"
    r"|pyproject\.toml|requirements\.(?:in|lock)"
    r"|src/eestifloodrisk/\w+\.py|src/eestifloodrisk/fixtures/synthetic_v1\.json"
    r"|tests/(?:unit|numerical|integration)/test_\w+\.py|tests/integration/expected_demo\.txt"
    r"|tests/unit/conftest\.py|tests/integration/conftest\.py"
)
REQUIRED_PATHS = {
    "README.md",
    ".github/workflows/ci.yml",
    "docs/architecture.md",
    "docs/data-sources.md",
    "docs/limitations.md",
    "docs/scientific-method.md",
    "docs/validation.md",
}
FORBIDDEN = {
    "email address": re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}\.[A-Za-z]{2,}"),
    "local path": re.compile(
        r"\b[A-Za-z]:[\\/]|\\\\[\w.-]+\\|\bfile:/|(?<!\w)~[\\/]|\\[U]sers\\"
        r"|(?<![\w.])/(?:home|Users|root|mnt|[a-z]/Users)/",
        re.I,
    ),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "access token": re.compile(
        r"gh[pousr]_\w{20,}|github_pat_\w{20,}|sk-[\w-]{20,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30,}"
    ),
    "assigned secret": re.compile(
        r"(?i)\b(?:api[_-]?key|secret|password|token)\b\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']"
    ),
}
LINK = re.compile(r"\[[^\]]*\]\(\s*<?([^)\s>]+)[^)]*\)")


def git(root: Path, *arguments: str) -> bytes:
    return subprocess.run(["git", *arguments], cwd=root, check=True, capture_output=True).stdout


def indexed_files(root: Path) -> list[tuple[str, str, str]]:
    """Return (mode, object id, name) of every entry in the Git index."""
    entries = git(root, "ls-files", "--stage", "-z").decode("utf-8").split("\0")
    result = []
    for entry in filter(None, entries):
        details, name = entry.split("\t", 1)
        mode, object_id, _stage = details.split(" ")
        result.append((mode, object_id, name))
    return result


def link_problem(target: str, source: str, names: set[str]) -> str | None:
    if re.match(r"https?://", target) or target.startswith("#"):
        return None
    if ":" in target or target.startswith(("/", "\\")):
        return "link is neither a web address nor a relative path"
    path = posixpath.normpath(posixpath.join(posixpath.dirname(source), target.split("#")[0]))
    if path == "." or path in names or any(name.startswith(path + "/") for name in names):
        return None
    return "broken link"


def check_file(mode: str, name: str, data: bytes, names: set[str]) -> list[str]:
    if mode not in REGULAR_FILE_MODES:
        return [f"{name}: links and submodules are not allowed"]
    problems = []
    if not APPROVED_PATHS.fullmatch(name):
        problems.append(f"{name}: path is not on the approved list")
    if len(data) > MAX_BYTES:
        return [*problems, f"{name}: {len(data)} bytes is over the {MAX_BYTES} byte limit"]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return [*problems, f"{name}: not UTF-8 text"]
    for number, line in enumerate(text.splitlines(), 1):
        for label, pattern in FORBIDDEN.items():
            if pattern.search(line):
                problems.append(f"{name}:{number}: looks like a {label}")
        if name.endswith(".md"):
            for target in LINK.findall(line):
                problem = link_problem(target, name, names)
                if problem:
                    problems.append(f"{name}:{number}: {problem}")
    return problems


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    files = indexed_files(root)
    if not files:
        print("No tracked files found; refusing to report success.")
        return 1
    names = {name for _, _, name in files}
    problems = [f"{name}: required file is missing" for name in sorted(REQUIRED_PATHS - names)]
    for mode, object_id, name in files:
        data = git(root, "cat-file", "blob", object_id) if mode in REGULAR_FILE_MODES else b""
        problems += check_file(mode, name, data, names)
    print("\n".join(problems) if problems else f"Checked {len(files)} files: no problems.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
