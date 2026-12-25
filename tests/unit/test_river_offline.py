"""The river command cannot reach the network and never writes."""

import ast
import subprocess
import sys
from pathlib import Path

from eestifloodrisk import river

TREE = ast.parse(Path(river.__file__).read_text(encoding="utf-8"))
ALLOWED = {
    "collections.abc",
    "dataclasses",
    "decimal",
    "fractions",
    "hashlib",
    "heapq",
    "itertools",
    "json",
    "math",
    "pathlib",
    "re",
    "typing",
    "unicodedata",
    "xml.etree",
}
NETWORK = {"socket", "_socket", "ssl", "http.client", "urllib.request", "urllib.error"}


def child(code, *arguments):
    done = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-c", code, *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


def test_only_the_agreed_modules_are_imported():
    imported = set()
    for node in ast.walk(TREE):
        if isinstance(node, ast.Import):
            imported |= {name.name for name in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            imported.add(node.module)
    assert {name for name in imported if name.split(".")[0] != "eestifloodrisk"} <= ALLOWED


def test_only_public_names_of_other_modules_are_used():
    for node in ast.walk(TREE):
        if isinstance(node, ast.ImportFrom):
            assert not any(name.name.startswith("_") for name in node.names)
        if isinstance(node, ast.Attribute):
            assert not node.attr.startswith("_") or node.attr == "__init__"


def test_no_code_is_loaded_or_made_from_text():
    names = {node.id for node in ast.walk(TREE) if isinstance(node, ast.Name)}
    assert not names & {"__import__", "importlib", "eval", "exec", "compile", "open"}


def test_importing_it_loads_no_network_module():
    code = "import sys, eestifloodrisk.river; print(*sys.modules)"
    loaded = set(child(code))
    assert "eestifloodrisk.river" in loaded
    assert not loaded & NETWORK


def test_files_are_opened_only_for_reading(tmp_path):
    from hashlib import sha256
    from json import dumps

    from eestifloodrisk.manifest import REQUIRED

    corners = "6474000 659000 6474000 660000 6474600 660000 6474000 659000"
    data = (
        '<w:FeatureCollection xmlns:w="http://www.opengis.net/wfs/2.0" xmlns:e="ee.maaamet.etak" '
        'xmlns:g="http://www.opengis.net/gml/3.2" numberMatched="1" numberReturned="1"><w:member>'
        "<e:e_203_vooluveekogu_a><e:nimetus>Emajõgi</e:nimetus><e:shape><g:Polygon "
        'srsName="urn:ogc:def:crs:EPSG::3301"><g:exterior><g:LinearRing><g:posList>'
        f"{corners}</g:posList></g:LinearRing></g:exterior></g:Polygon></e:shape>"
        "</e:e_203_vooluveekogu_a></w:member></w:FeatureCollection>"
    ).encode()
    manifest = {
        **{field: "invented for this test" for field in REQUIRED},
        **river.FIXED_VALUES,
        "permissions": {"use_locally": True, "redistribute_source": True, "publish_derived": True},
        "query": river.QUERY,
        "file": "outline.xml",
        "bytes": len(data),
        "sha256": sha256(data).hexdigest(),
    }
    (tmp_path / "outline.xml").write_bytes(data)
    (tmp_path / "manifest.json").write_text(dumps(manifest), encoding="utf-8")
    code = """
import os, sys
from decimal import Decimal
from pathlib import Path
from eestifloodrisk.river import river_report
seen = []
def watch(event, arguments):
    if event == "open":
        seen.append(arguments)
    elif event.split(".")[0] in ("os", "shutil", "subprocess", "tempfile") and "dir" not in event:
        seen.append((event, "w", 0))
sys.addaudithook(watch)
river_report(Decimal("26.7261808"), Decimal("58.3800219"), Path(sys.argv[1]))
writing = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
for path, mode, flags in list(seen):
    print(Path(str(path)).name, mode.replace("b", ""), flags & writing)
"""
    shown = child(code, str(tmp_path / "manifest.json"))
    assert shown == ["manifest.json", "r", "0", "outline.xml", "r", "0"]
    assert sorted(path.name for path in tmp_path.iterdir()) == ["manifest.json", "outline.xml"]
