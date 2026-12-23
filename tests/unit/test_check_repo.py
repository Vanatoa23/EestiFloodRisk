import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "check_repo", Path(__file__).parents[2] / "tools" / "check_repo.py"
)
check_repo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_repo)


def problems(tmp_path, text, name="README.md", mode="100644"):
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return check_repo.check_file(tmp_path, mode, name)


def test_clean_file_passes(tmp_path):
    assert problems(tmp_path, "Plain text and [a site](https://example.org).\n") == []


# Split strings keep this file itself clean for the same check.
@pytest.mark.parametrize(
    "text",
    [
        "someone" + "@example.org",
        "C:" + "\\Users\\someone\\file",
        "/home" + "/someone/file",
        "-----BEGIN " + "PRIVATE KEY-----",
        "ghp_" + "a" * 36,
        "api_key" + " = 'abcdefgh1234'",
        "[missing](docs/none.md)",
    ],
)
def test_private_patterns_and_broken_links_are_found(tmp_path, text):
    assert len(problems(tmp_path, text)) == 1


def test_unapproved_paths_links_and_large_files_are_found(tmp_path):
    assert "approved list" in problems(tmp_path, "x", name="notes.md")[0]
    assert "links and submodules" in problems(tmp_path, "x", mode="120000")[0]
    assert "limit" in problems(tmp_path, "x" * 200_001)[0]
