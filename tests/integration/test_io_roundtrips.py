"""Integration (after the merge): WP-io with the real ops of other packages and the core's extension index
(ARCHITECTURE.md 8.2 acceptance "Integration"; mesh.repair of 8.5 and slice.run of 8.12 by their documented
signatures; the 8.1 integration item that waits for WP-io: readers resolve through a warm manifest)."""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from cad_for_ai.testing import approx, call, envelope, fixture_model

pytestmark = pytest.mark.integration


def _stl_bytes(corners: np.ndarray) -> bytes:
    """Binary STL of triangles given as an (n, 3, 3) array of corners (normals zero: readers recompute them)."""
    rec = np.zeros(len(corners), dtype=[("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["v"] = corners
    return b"\0" * 80 + struct.pack("<I", len(rec)) + rec.tobytes()


def _orca_missing() -> str | None:
    """None when slice.run is registered and OrcaSlicer is found, else the reason."""
    from cad_for_ai.core.registry import active, requirement_missing

    try:
        active().get("slice.run")
    except Exception as exc:  # noqa: BLE001 - WP-slice has not landed in this tree
        return f"slice.run is not registered: {exc}"
    try:
        return requirement_missing("tool:orca")
    except Exception as exc:  # noqa: BLE001 - no slicer adapter registered yet
        return str(exc)


@pytest.mark.brep
def test_step_round_trip_keeps_bracket_face_names(ws: Any) -> None:
    """fixture:bracket has 11 named faces (4.15). io.write to STEP (XCAF face names plus a sidecar) and io.read back
    keep >= 95 % of them (11 x 0.95 = 10.45, so all 11), each on a face of the same area (rel 1e-6, the B-rep is
    exact), first through the sidecar, then, with the sidecar deleted, through the XCAF names alone (restored
    "embedded"); V stays the fixture's exact volume."""
    bracket, exact = fixture_model("bracket")
    faces = sorted({bracket.names.name(i) for i in range(len(bracket.faces()))} - {None})
    assert len(faces) == 11
    wrote = call("io.write", model="fixture:bracket", path="out/bracket.step")
    assert wrote.data["format"] == "step" and wrote.data.get("sidecar")
    for how in ("sidecar", "embedded"):
        res = call("io.read", path="out/bracket.step")
        back = res.models["out"]
        assert res.data["kind"] == "brep" and res.data["restored"] == how
        kept = [name for name in faces if back.names.ids(name)]
        assert len(kept) >= 0.95 * len(faces), (how, sorted(set(faces) - set(kept)))
        for name in kept:
            i, j = back.names.ids(name)[0], bracket.names.ids(name)[0]
            assert back.face_props(i).area_mm2 == approx(bracket.face_props(j).area_mm2, rel=1e-6), name
        assert res.data["volume_mm3"] == approx(exact["volume_mm3"], rel=1e-6)
        (Path(ws.root) / wrote.data["sidecar"]).unlink(missing_ok=True)


def test_heal_repairs_a_cube_missing_a_face(ws: Any) -> None:
    """fixture:cube (10 mm) as a binary STL without its two top triangles: io.read gives a surface with W_NOT_SOLID
    (negative control); io.read heal=true runs the real mesh.repair, which caps the planar square hole, so the
    result is a watertight mesh of V = 10^3 = 1000 mm3 (the STL's float32 corners are exact integers and the cap is
    the missing square, so rel 1e-9) without W_NOT_SOLID."""
    cube, exact = fixture_model("cube")
    verts, tris = (np.asarray(a, dtype=float) for a in cube.arrays()[:2])
    corners = verts[tris.astype(int)]
    top = corners[:, :, 2].min(axis=1) > corners[:, :, 2].max() - 1e-9
    assert int(top.sum()) == 2
    target = Path(ws.root) / "parts" / "open_cube.stl"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(_stl_bytes(corners[~top]))
    plain = envelope("io.read", path="parts/open_cube.stl", units="mm")
    assert plain["ok"] and plain["data"]["kind"] == "surface"
    assert "W_NOT_SOLID" in [w["code"] for w in plain.get("warn", [])]
    healed = envelope("io.read", path="parts/open_cube.stl", units="mm", heal=True)
    assert healed["ok"] and healed["data"]["kind"] == "mesh" and healed["data"]["watertight"] is True
    assert healed["data"]["volume_mm3"] == approx(exact["volume_mm3"], rel=1e-9)
    assert "W_NOT_SOLID" not in [w["code"] for w in healed.get("warn", [])]


@pytest.mark.slicer
def test_3mf_from_io_write_slices(ws: Any) -> None:
    """fixture:box (10 x 20 x 30 mm) written by io.write to 3MF and read back (V = 6000 mm3) slices through
    slice.run with the generic profiles: a toolpath of at least 30 / 0.4 = 75 layers (no layer is taller than the
    0.4 mm nozzle) and positive filament use. Skipped without WP-slice or OrcaSlicer."""
    missing = _orca_missing()
    if missing:
        pytest.skip(f"OrcaSlicer not available: {missing}")
    call("io.write", model="fixture:box", path="out/box.3mf")
    back = envelope("io.read", path="out/box.3mf")
    assert back["ok"] and back["data"]["volume_mm3"] == approx(6000.0, rel=1e-9)
    env = envelope("slice.run", model=back["models"]["out"])
    assert env["ok"], env.get("error")
    assert env["data"]["layers"] >= 75 and env["data"]["filament_mm3"] > 0


def _python(code: str, cwd: Path) -> dict[str, Any]:
    """Run `code` in a fresh interpreter (this test's environment: its workspace, cache and config directories);
    its last stdout line is JSON."""
    env = dict(os.environ)
    env["CADFORAI_MAX_WORKERS"] = "2"
    proc = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.mark.brep
def test_fresh_process_reads_step_and_3mf_through_the_extension_index(ws: Any, tmp_path: Path) -> None:
    """WP-core's integration item (8.1): with a warm manifest, a fresh process that has imported no format module
    finds the STEP and 3MF readers through the extension index (importing only their modules, no op module) and
    reads files written by io.write: fixture:cube as 3MF (V = 10^3 = 1000 mm3) and fixture:bracket as STEP (V = the
    fixture's exact volume, a B-rep)."""
    _, bracket = fixture_model("bracket")
    call("io.write", model="fixture:cube", path="out/cube.3mf")
    call("io.write", model="fixture:bracket", path="out/bracket.step")
    out_dir = Path(ws.root) / "out"
    files = {".3mf": (out_dir / "cube.3mf").as_posix(), ".step": (out_dir / "bracket.step").as_posix()}
    cache = (tmp_path / "manifest").as_posix()
    cold = _python(
        f"""
        import json
        from cad_for_ai.core.registry import Registry
        reg = Registry(packages=("cad_for_ai.ops",), plugins=False, cache_dir={cache!r})
        reg.manifest()
        print(json.dumps({{"readers": reg.extension_keys("reader")}}))
        """,
        tmp_path,
    )
    assert {".3mf", ".step"} <= set(cold["readers"])
    warm = _python(
        f"""
        import json, sys
        from pathlib import Path
        from cad_for_ai.core.ctx import Ctx
        from cad_for_ai.core.registry import Registry
        reg = Registry(packages=("cad_for_ai.ops",), plugins=False, cache_dir={cache!r})
        out = {{"before": sorted(m for m in sys.modules if m.startswith(("cad_for_ai.lib.formats.", "cad_for_ai.ops.")))}}
        for ext, path in {files!r}.items():
            spec = reg.extension("reader", ext)
            model = spec.func(Path(path), units=None, ctx=Ctx(op="io.read"))
            if model.kind == "mesh":
                volume = model.volume_mm3()
            else:
                volume = sys.modules[spec.func.__module__].brep_stats(model)["volume_mm3"]
            out[ext] = [spec.func.__module__, model.kind, volume]
        out["ops"] = sorted(m for m in sys.modules if m.startswith("cad_for_ai.ops."))
        print(json.dumps(out))
        """,
        tmp_path,
    )
    assert warm["before"] == [] and warm["ops"] == []
    assert warm[".3mf"][:2] == ["cad_for_ai.lib.formats.threemf", "mesh"]
    assert warm[".3mf"][2] == approx(1000.0, rel=1e-9)
    assert warm[".step"][:2] == ["cad_for_ai.lib.formats.step", "brep"]
    assert warm[".step"][2] == approx(bracket["volume_mm3"], rel=1e-6)
