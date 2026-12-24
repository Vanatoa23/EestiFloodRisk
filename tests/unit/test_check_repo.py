import importlib.util
import subprocess
import time
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "check_repo", Path(__file__).parents[2] / "tools" / "check_repo.py"
)
check_repo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_repo)


SLASH = chr(92)
NAMES = {"README.md", "docs/validation.md"}


def problems(text, name="README.md", mode="100644"):
    return check_repo.check_file(mode, name, text.encode("utf-8"), NAMES)


@pytest.mark.parametrize(
    "text",
    [
        "Plain text and [a site](https://example.org/a:b).",
        "[file](docs/validation.md), [part](docs/validation.md#holdouts), [folder](docs)",
        "[here](#section), [root](./)",
    ],
)
def test_clean_text_passes(text):
    assert problems(text) == []


# Joined strings keep this file itself clean for the same check.
@pytest.mark.parametrize(
    "text",
    [
        "someone" + "@example.org",
        "C:" + SLASH + "work",
        "D:" + "/work/file",
        SLASH * 2 + "server" + SLASH + "share",
        "/home" + "/someone/file",
        "file" + ":///srv/data",
        "-----BEGIN " + "PRIVATE KEY-----",
        "ghp_" + "a" * 36,
        "api_key" + " = 'abcdefgh1234'",
        "~" + "/notes/file",
        SLASH + "Users" + SLASH + "someone",
        "[missing](docs/none.md)",
        '[titled](docs/none.md "Title")',
        "[absolute](/srv/data)",
        "[outside](../other.md)",
    ],
)
def test_private_patterns_and_bad_links_are_found(text):
    assert len(problems(text)) == 1


def test_diagnostics_do_not_repeat_the_private_text():
    assert "someone" not in problems("C:" + SLASH + "someone")[0]


def test_unapproved_paths_links_and_large_files_are_found():
    assert "approved list" in problems("x", name="notes.md")[0]
    assert "links and submodules" in problems("x", mode="120000")[0]
    assert "limit" in problems("x" * 200_001)[0]


def test_long_lines_are_checked_quickly():
    started = time.perf_counter()
    assert problems("x" * 199_000) == []
    assert time.perf_counter() - started < 10


def test_committed_content_is_checked_not_the_working_copy(tmp_path):
    def git(*arguments):
        subprocess.run(["git", *arguments], cwd=tmp_path, check=True, capture_output=True)

    git("init")
    file = tmp_path / "README.md"
    file.write_text("someone" + "@example.org", encoding="utf-8")
    git("add", "README.md")
    file.write_text("clean", encoding="utf-8")
    [(mode, object_id, name)] = check_repo.indexed_files(tmp_path)
    data = check_repo.git(tmp_path, "cat-file", "blob", object_id)
    assert len(check_repo.check_file(mode, name, data, {name})) == 1
