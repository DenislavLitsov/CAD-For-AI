"""Integration (run after merge): WP-mesh repair and decimation of models read and written by WP-io (ARCHITECTURE.md
8.5 "Attributes": a textured GLB with one missing triangle repairs by hole filling with its UVs and material table
kept, and the watertight result survives mesh.decimate with them; 8.2 io.read / io.write signatures)."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.kernel.mesh import Material
from cad_for_ai.testing import approx, call, envelope, fixture_model

pytestmark = pytest.mark.integration


def _textured_sphere_missing_one_triangle() -> object:
    """fixture:sphere (r 10) as a surface with UVs from longitude and height, two materials (upper half "red", lower
    "grey" as two labels) and its first triangle removed."""
    sphere, _ = fixture_model("sphere")
    surf = sphere.to_surface()
    verts = np.asarray(surf.verts)
    tris = np.asarray(surf.tris)
    uv = np.column_stack([(np.arctan2(verts[:, 1], verts[:, 0]) + np.pi) / (2 * np.pi), verts[:, 2] / 20.0])
    upper = verts[tris].mean(axis=1)[:, 2] > 10.0
    labels = np.where(upper, 2, 1).astype(np.uint32)
    names = surf.names.copy()
    names.add("ball.lower", [1])
    names.add("ball.upper", [2])
    names.set_material([1], 0)
    names.set_material([2], 1)
    return surf.evolve(
        tris=tris[1:],
        labels=labels[1:],
        attrs={"uv": uv},
        materials=(Material("grey"), Material("red", base_color=(0.8, 0.1, 0.1, 1.0))),
        names=names,
    )


def test_glb_with_a_missing_triangle_repairs_and_decimates(ws: object) -> None:
    """io.write the open textured sphere to GLB (metres, x 1/1000) and io.read it back (x 1000): a surface with
    W_NOT_SOLID. mesh.repair fills the one-triangle hole (holes_filled 1, watertight) keeping the UV channels and the
    two materials; mesh.decimate at tol 0.05 keeps them too, with a measured Hausdorff <= 0.05; the volume stays
    within 0.2 % of the polygon sphere's (the hole is one small triangle)."""
    wrote = call("io.write", model=_textured_sphere_missing_one_triangle(), path="parts/open_ball.glb")
    assert wrote.data["format"] == "glb"
    env = envelope("io.read", path="parts/open_ball.glb")
    assert env["ok"] and env["data"]["kind"] == "surface"
    assert "W_NOT_SOLID" in [w["code"] for w in env.get("warn", [])]
    surf = call("io.read", path="parts/open_ball.glb").models["out"]
    fixed = call("mesh.repair", model=surf)
    mesh = fixed.models["out"]
    assert fixed.data["holes_filled"] == 1 and fixed.data["watertight"] is True
    assert fixed.data["voxel_remeshed"] is False
    assert mesh.props == ("u", "v") and [m.name for m in mesh.materials] == ["grey", "red"]
    _, exact = fixture_model("sphere")
    assert mesh.volume_mm3() == approx(exact["volume_mm3"], rel=2e-3)
    res = call("mesh.decimate", model=mesh, tol_mm=0.05)
    out = res.models["out"]
    assert res.data["tris_after"] < mesh.tris() and res.data["hausdorff_mm"] <= 0.05
    assert out.props == ("u", "v") and [m.name for m in out.materials] == ["grey", "red"]


def test_stl_written_by_io_repairs_after_a_face_is_lost(ws: object) -> None:
    """io.write the cube surface missing its top face (fixture:mesh_open_cube) to STL and io.read it back: a surface
    (STL keeps no names without the sidecar); mesh.repair closes the 10 x 10 hole to V 1000.000 with a
    <feature>.fill face."""
    cube, _ = fixture_model("mesh_open_cube")
    call("io.write", model=cube, path="parts/open_cube.stl", sidecar=False)
    surf = call("io.read", path="parts/open_cube.stl").models["out"]
    assert surf.kind == "surface"
    res = call("mesh.repair", model=surf, feature="fix")
    assert res.data["holes_filled"] == 1 and res.models["out"].volume_mm3() == approx(1000.0, rel=1e-9)
    assert "fix.fill" in res.models["out"].names.names()


def test_repairing_an_open_stl_file_says_the_input_was_open(ws: object) -> None:
    """mesh.repair straight from an open STL file: WP-io's reader warns W_NOT_SOLID about the input, and the summary
    states that the input (not a closed solid) is closed now, next to watertight True (the trailing marker would
    otherwise read as if the result were open); V 1000.000."""
    cube, _ = fixture_model("mesh_open_cube")
    call("io.write", model=cube, path="parts/open_top.stl", sidecar=False)
    env = envelope("mesh.repair", model="parts/open_top.stl")
    assert env["ok"] and env["data"]["watertight"] is True and env["data"]["holes_filled"] == 1
    assert "W_NOT_SOLID" in [w["code"] for w in env.get("warn", [])]
    assert "the input (not a closed solid) is closed now" in env["summary"]
    assert not env["summary"].endswith("(not a closed solid)")
