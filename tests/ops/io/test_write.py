"""Acceptance tests of io.write (section 8.2). Written files are checked with independent readers where one exists
(numpy for STL, zipfile + ElementTree for 3MF, trimesh for OBJ/PLY/OFF/GLB, ezdxf for DXF, OCP for STEP)."""

from __future__ import annotations

import json
import math
import re
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import cad_for_ai as cad
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.testing import call, envelope, fixture_model


def _root() -> Path:
    return Path(Workspace.find().root)


def _model(out: object) -> object:
    """The produced model: Result.models loads "name@vN" refs on access; a ref string is loaded here."""
    return cad.load(out) if isinstance(out, str) else out


def _plate() -> SketchModel:
    """100 x 50 plate with four d5 holes 10 mm from the edges."""
    ents = [{"id": "e0", "type": "polyline", "pts": [[0, 0], [100, 0], [100, 50], [0, 50]], "closed": True}]
    for k, (x, y) in enumerate([(10, 10), (90, 10), (90, 40), (10, 40)], start=1):
        ents.append({"id": f"e{k}", "type": "circle", "c": [x, y], "r": 2.5})
    return SketchModel(entities=ents)


def _volume(verts: np.ndarray, faces: np.ndarray) -> float:
    """Signed volume of a closed triangle mesh (divergence theorem), an independent check."""
    a, b, c = (verts[faces[:, k]] for k in range(3))
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


@pytest.mark.parametrize("fmt", ["stl", "obj", "ply", "off", "glb", "3mf"])
def test_box_writes_every_mesh_format(fmt: str) -> None:
    """fixture:box written to each mesh format holds V = 10 x 20 x 30 = 6000 mm3 for an independent reader (trimesh;
    numpy for STL; zipfile for 3MF), 12 triangles, and a sidecar for the formats without an embedded record."""
    res = call("io.write", model="fixture:box", path=f"out/box.{fmt}")
    target = _root() / res.data["path"]
    assert target.is_file() and res.data["bytes"] == target.stat().st_size
    assert res.data["tris"] == 12 and res.data["format"] == fmt
    if fmt == "stl":
        rec = np.frombuffer(target.read_bytes()[84:], dtype=[("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")])
        corners = rec["v"].astype(np.float64).reshape(-1, 3)
        volume = _volume(corners, np.arange(len(corners)).reshape(-1, 3))
    elif fmt == "3mf":
        from xml.etree import ElementTree as ET

        with zipfile.ZipFile(target) as zf:
            doc = ET.fromstring(zf.read("3D/3dmodel.model"))
            assert "Metadata/cadforai.json" in zf.namelist()
        ns = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
        verts = np.array([[float(v.get(k)) for k in "xyz"] for v in doc.iterfind(".//m:vertex", ns)])
        faces = np.array([[int(t.get(k)) for k in ("v1", "v2", "v3")] for t in doc.iterfind(".//m:triangle", ns)])
        volume = _volume(verts, faces)
        assert doc.get("unit") == "millimeter"
    else:
        import trimesh

        scene = trimesh.load(str(target), force="scene")
        mesh = scene.to_geometry() if hasattr(scene, "to_geometry") else scene.dump(concatenate=True)
        scale = 1e9 if fmt == "glb" else 1.0  # glTF is metres: m3 -> mm3
        volume = float(mesh.volume) * scale
    assert volume == pytest.approx(6000.0, rel=1e-9)
    has_sidecar = fmt not in ("glb", "3mf")
    assert ("sidecar" in res.data) == has_sidecar
    assert ("sidecar" in res.files) == has_sidecar


def test_dxf_plate_with_holes(tmp_path: Path) -> None:
    """DXF R2000 export of a 100 x 50 plate with 4 x d5 holes: ezdxf sees AC1015, $INSUNITS 4 and four circles r 2.5;
    re-import gives area 100 x 50 - 4 pi 2.5^2 = 4921.460 mm2 and identical arcs (centres and radii), with and
    without the sidecar."""
    ezdxf = pytest.importorskip("ezdxf")
    res = call("io.write", model=_plate(), path="out/plate.dxf")
    target = _root() / res.data["path"]
    doc = ezdxf.readfile(str(target))
    assert doc.dxfversion == "AC1015" and doc.header["$INSUNITS"] == 4 and not doc.audit().errors
    circles = sorted((tuple(e.dxf.center)[:2], e.dxf.radius) for e in doc.modelspace().query("CIRCLE"))
    assert circles == [((10, 10), 2.5), ((10, 40), 2.5), ((90, 10), 2.5), ((90, 40), 2.5)]
    expected = 5000.0 - 4.0 * math.pi * 2.5**2
    back = call("io.read", path=res.data["path"])
    assert back.data["area_mm2"] == pytest.approx(expected, abs=1e-9) and back.data["restored"] == "sidecar"
    (_root() / res.data["sidecar"]).unlink()
    bare = call("io.read", path=res.data["path"])
    assert bare.data["area_mm2"] == pytest.approx(4921.460, abs=5e-4) and bare.data["restored"] == "none"
    arcs = sorted((tuple(e["c"]), e["r"]) for e in _model(bare.models["out"]).entities if e["type"] == "circle")
    assert arcs == sorted((tuple(e["c"]), e["r"]) for e in _plate().entities if e["type"] == "circle")


def test_svg_viewbox_is_the_bounding_box() -> None:
    """The plate's SVG viewBox equals its bounding box in mm: x 0..100, y 0..50 written y-down as "0 -50 100 50",
    width 100mm and height 50mm."""
    res = call("io.write", model=_plate(), path="out/plate.svg")
    text = (_root() / res.data["path"]).read_text(encoding="utf-8")
    view = [float(v) for v in re.search(r'viewBox="([^"]+)"', text).group(1).split()]
    assert view == [0.0, -50.0, 100.0, 50.0]
    assert 'width="100mm"' in text and 'height="50mm"' in text
    back = call("io.read", path=res.data["path"])
    assert back.data["area_mm2"] == pytest.approx(5000.0 - 25.0 * math.pi, abs=1e-9)


@pytest.mark.brep
def test_brep_to_stl_reports_tessellation() -> None:
    """A B-rep cylinder r 5 h 20 written as STL is tessellated at tol_mm = 0.05: method tess, accuracy.abs_mm 0.05;
    the triangles' volume lies below pi 5^2 20 = 1570.796 mm3 by less than the chord bound
    2 pi r tol h + 2 x (2 pi r tol r / 2) = 2 pi 5 0.05 (20 + 5) = 39.27 mm3."""
    res = call("io.write", model="fixture:cylinder:kernel=brep", path="out/cyl.stl", tol_mm=0.05)
    assert res.method == "tess" and res.accuracy["abs_mm"] == pytest.approx(0.05)
    back = call("io.read", path=res.data["path"])
    exact = math.pi * 25.0 * 20.0
    assert exact - 2 * math.pi * 5 * 0.05 * 25 <= back.data["volume_mm3"] <= exact


@pytest.mark.brep
def test_step_inch_round_trip() -> None:
    """io.write units=in writes a STEP whose header unit is INCH (OCP's FileUnits); io.read gives the 10 x 20 x 30 box
    back: V = 6000 mm3, the six names restored."""
    from OCP.collections import Sequence_TCollection_AsciiString as Seq
    from OCP.STEPControl import STEPControl_Reader

    res = call("io.write", model="fixture:box:kernel=brep", path="out/box.step", units="in")
    target = _root() / res.data["path"]
    rd = STEPControl_Reader()
    rd.ReadFile(str(target))
    lengths, angles, solids = Seq(), Seq(), Seq()
    rd.FileUnits(lengths, angles, solids)
    assert lengths.Value(1).ToCString().lower() == "inch"
    back = call("io.read", path=res.data["path"])
    assert back.data["volume_mm3"] == pytest.approx(6000.0, rel=1e-9) and back.data["names"] == 6


def test_sidecar_false_writes_none() -> None:
    """sidecar=false writes no <file>.cadforai.json (negative control: the default writes one); the STL then reads
    with segmented import.f<k> names."""
    res = call("io.write", model="fixture:box", path="out/plain.stl", sidecar=False)
    assert "sidecar" not in res.data and not (_root() / "out" / "plain.stl.cadforai.json").exists()
    with_side = call("io.write", model="fixture:box", path="out/named.stl")
    assert (_root() / with_side.data["sidecar"]).is_file()
    back = call("io.read", path="out/plain.stl", units="mm")
    assert _model(back.models["out"]).names.names() == [f"import.f{k}" for k in range(1, 7)]


def test_path_outside_workspace(tmp_path: Path) -> None:
    """A FileOut outside the workspace is E_PATH_OUTSIDE (produced files always stay inside)."""
    with pytest.raises(CadError) as info:
        call("io.write", model="fixture:box", path=(tmp_path / "elsewhere" / "box.stl").as_posix())
    assert info.value.code == "E_PATH_OUTSIDE"


def test_kind_and_format_errors() -> None:
    """A mesh cannot be written as STEP (E_KERNEL_MISMATCH, never an implicit mesh -> B-rep); an unknown extension
    is E_PARAM_RANGE listing the writable formats."""
    with pytest.raises(CadError) as info:
        call("io.write", model="fixture:box", path="out/box.step")
    assert info.value.code == "E_KERNEL_MISMATCH"
    with pytest.raises(CadError) as info:
        call("io.write", model="fixture:box", path="out/box.xyz9")
    assert info.value.code == "E_PARAM_RANGE" and "3mf" in info.value.allowed


def test_units_and_ascii_stl() -> None:
    """units=cm divides coordinates by 10 (the 30 mm edge is 3 in the file) and binary=false writes ASCII STL."""
    res = call("io.write", model="fixture:box", path="out/box_cm.stl", units="cm", binary=False)
    text = (_root() / res.data["path"]).read_text(encoding="ascii")
    assert text.startswith("solid") and res.data["units"] == "cm"
    zs = [float(line.split()[3]) for line in text.splitlines() if line.strip().startswith("vertex")]
    assert max(zs) == pytest.approx(3.0)
    back = call("io.read", path=res.data["path"])
    assert back.data["volume_mm3"] == pytest.approx(6000.0, rel=1e-6) and back.data["units_source"] == "sidecar"


def test_assembly_to_3mf_and_stl() -> None:
    """An asm of two boxes 50 mm apart: 3MF keeps two build items (read back as an asm of 2 parts), STL merges them
    into one mesh of 2 bodies and 2 x 6000 mm3."""
    from cad_for_ai.kernel.asm import AsmModel, PartRef

    box, _ = fixture_model("box")
    move = np.eye(4)
    move[0, 3] = 50.0
    asm = AsmModel(
        parts={"a": PartRef(box.version_hash(), "a"), "b": PartRef(box.version_hash(), "b")},
        placements={"b": move},
    ).with_parts({"a": box, "b": box})
    res = call("io.write", model=asm, path="out/pair.3mf")
    assert res.data["entities"] == 2
    back = call("io.read", path="out/pair.3mf")
    assert back.data["kind"] == "asm" and back.data["bodies"] == 2
    assert back.data["volume_mm3"] == pytest.approx(12000.0)
    merged = call("io.write", model=asm, path="out/pair.stl")
    flat = call("io.read", path=merged.data["path"])
    assert flat.data["bodies"] == 2 and flat.data["volume_mm3"] == pytest.approx(12000.0)


def test_envelope_lists_files_and_is_never_cached() -> None:
    """The envelope names files.out (and files.sidecar); io.write is cacheable=False, so a repeat is a fresh run."""
    first = envelope("io.write", model="fixture:cube", path="out/c.stl")
    second = envelope("io.write", model="fixture:cube", path="out/c.stl")
    assert first["files"] == {"out": "out/c.stl", "sidecar": "out/c.stl.cadforai.json"}
    assert first["id"] != second["id"] and "cached" not in second.get("meta", {})
    record = json.loads((_root() / "out" / "c.stl.cadforai.json").read_text(encoding="utf-8"))
    assert record["cadforai"] == 1 and record["units"] == "mm" and record["tris"] == 12


# --- fixes after the reviews (fix-io) ----------------------------------------------------------------------------------


def _warn_codes(env: dict) -> list[str]:
    return sorted(w["code"] for w in env.get("warn", []))


@pytest.mark.parametrize(
    "fmt",
    ["stl", "obj", "ply", "off", *[pytest.param(fmt, marks=pytest.mark.brep) for fmt in ("step", "iges", "brep")]],
)
def test_a_file_that_is_busy_when_it_is_read_back(fmt: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """io.write opens the file that it has written once more, for the sidecar. When another program or call replaces it
    at that moment, Windows refuses to open it. The next try finds it."""
    tried: list[object] = []
    real_open, real_read = open, Path.read_bytes

    def fail_once(file: object) -> None:
        if str(file).endswith(f"busy.{fmt}") and not tried:
            tried.append(file)
            raise PermissionError(13, "Permission denied", str(file))

    def busy_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        if "r" in mode:
            fail_once(file)
        return real_open(file, mode, *args, **kwargs)

    def busy_read(self: Path) -> bytes:
        fail_once(self)
        return real_read(self)

    monkeypatch.setattr("builtins.open", busy_open)
    monkeypatch.setattr(Path, "read_bytes", busy_read)
    kernel = "brep" if fmt in ("step", "iges", "brep") else "mesh"
    res = call("io.write", model=f"fixture:box:kernel={kernel}", path=f"out/busy.{fmt}")
    assert tried and (_root() / res.data["sidecar"]).is_file()


def test_path_outside_names_the_parameter() -> None:
    """E_PATH_OUTSIDE names param path and offers a path inside the workspace as the retry (review rev-io-use N4)."""
    with pytest.raises(CadError) as info:
        call("io.write", model="fixture:box", path="../escape.stl")
    assert info.value.code == "E_PATH_OUTSIDE" and info.value.param == "path"
    assert info.value.retry == {"path": "out/escape.stl"} and "out/escape.stl" in info.value.fix


def test_format_that_contradicts_the_extension_warns() -> None:
    """format=3mf into a .stl path writes the 3MF but warns W_IO_FORMAT_MISMATCH (review rev-io-use N5); negative
    control: a format= that agrees with the extension warns nothing."""
    env = envelope("io.write", model="fixture:box", path="out/box.stl", format="3mf")
    assert env["data"]["format"] == "3mf" and _warn_codes(env) == ["W_IO_FORMAT_MISMATCH"]
    ok = envelope("io.write", model="fixture:box", path="out/box2.stl", format="stl")
    assert "warn" not in ok


def test_unknown_layer_rename_is_an_error() -> None:
    """layers= keyed by a layer the model does not have is E_PARAM_RANGE (param layers, the layers in allowed, the
    close name in did_you_mean) instead of a silent no-op (review rev-io-use F5); a valid rename writes the new name."""
    from cad_for_ai.kernel.flat import FlatModel

    line = {"id": "e0", "type": "line", "p0": [0, 0], "p1": [10, 0]}
    flat = FlatModel(layers={"VISIBLE": [line], "HIDDEN": [dict(line)]})
    with pytest.raises(CadError) as info:
        call("io.write", model=flat, path="out/v.dxf", layers={"VISBLE": "CUT"})
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "layers"
    assert list(info.value.allowed) == ["HIDDEN", "VISIBLE"] and list(info.value.did_you_mean) == ["VISIBLE"]
    call("io.write", model=flat, path="out/v.dxf", layers={"VISIBLE": "CUT", "HIDDEN": ""})
    text = (_root() / "out" / "v.dxf").read_text(encoding="ascii")
    assert "\nCUT\n" in text and "HIDDEN" not in text


def test_float32_formats_warn_low_resolution() -> None:
    """A box moved to x = 100000.004 mm: float32 spacing there is 2^-7 = 0.0078 mm, so PLY and glTF (float32
    positions, like STL) move vertices by about 0.0038 mm > 0.001 and warn W_LOW_RESOLUTION (review rev-io-correct
    F13); OBJ and OFF (10 decimals) and 3MF (12 digits) keep the coordinates and warn nothing."""
    box, _ = fixture_model("box")
    far = cad.save(box.translate((100000.004, 0.0, 0.0)), "far")
    for fmt, warned in (("stl", True), ("ply", True), ("glb", True), ("gltf", True), ("obj", False), ("off", False)):
        env = envelope("io.write", model=far, path=f"out/far.{fmt}")
        assert ("W_LOW_RESOLUTION" in _warn_codes(env)) is warned, fmt
    back = call("io.read", path="out/far.obj", units="mm")
    assert back.data["bbox_min_mm"][0] == pytest.approx(99995.004, abs=1e-6)
