"""Offline checks for the sample models and local files loaded by the viewer prototype."""

import json
import struct
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import pytest

pytestmark = pytest.mark.integration
PROTOTYPE = Path(__file__).resolve().parents[2] / "viewer" / "prototype"
ASSETS = PROTOTYPE / "assets"


def test_local_page_assets_exist() -> None:
    class Page(HTMLParser):
        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            if tag in ("link", "script"):
                url = urlsplit(dict(attrs).get("src" if tag == "script" else "href") or "")
                if url.path and not url.scheme and not url.netloc:
                    references.add(url.path)

    references: set[str] = set()
    page = Page()
    page.feed((PROTOTYPE / "index.html").read_text(encoding="utf-8"))
    page.close()
    assert "js/app.js" in references
    for path in references:
        assert (PROTOTYPE / path).is_file(), path


def test_every_demo_version_has_a_mesh_and_sidecar() -> None:
    meshes = {p.stem for p in ASSETS.glob("*.glb")}
    assert meshes == {p.stem for p in ASSETS.glob("*.json")}
    # The simulated edit adds bracket v3 after the two versions shown at startup.
    assert {"bracket_v1", "bracket_v2", "bracket_v3", "plate_v1", "foot_v1", "hexbar_v1", "sleeve_v1"} <= meshes


@pytest.mark.parametrize("path", [pytest.param(p, id=p.stem) for p in sorted(ASSETS.glob("*.glb"))])
def test_scene_faces_match_sidecar(path: Path) -> None:
    """The viewport resolves picked faces by exact glTF mesh names, including punctuation and indices."""
    data = path.read_bytes()
    magic, version, length, size, kind = struct.unpack_from("<4sIII4s", data)
    assert (magic, version, length, kind) == (b"glTF", 2, len(data), b"JSON")
    gltf = json.loads(data[20 : 20 + size])
    binary_size, kind = struct.unpack_from("<I4s", data, 20 + size)
    assert kind == b"BIN\0" and 28 + size + binary_size == len(data)

    sidecar = json.loads(path.with_suffix(".json").read_bytes())
    scene = gltf["scenes"][gltf["scene"]]
    (root,) = (gltf["nodes"][i] for i in scene["nodes"])
    assert root["name"] == sidecar["model"]
    assert root["name"].replace("@v", "_v") == path.stem
    rows = sidecar["faces"]["rows"]
    faces = [dict(zip(sidecar["faces"]["cols"], row, strict=True)) for row in rows]
    expected = {face["name"]: face["tris"] for face in faces}
    assert len(expected) == len(rows) == len(root["children"]) > 0
    actual = {}
    for child in root["children"]:
        mesh = gltf["meshes"][gltf["nodes"][child]["mesh"]]
        (primitive,) = mesh["primitives"]
        count = gltf["accessors"][primitive["indices"]]["count"]
        assert primitive.get("mode", 4) == 4 and count > 0 and count % 3 == 0
        actual[mesh["name"]] = count // 3
    assert actual == expected
    assert sum(actual.values()) == sidecar["tess"]["tris"]
    for finding in sidecar.get("overlay", {}).get("findings", []):
        assert set(finding["faces"]) <= actual.keys()
