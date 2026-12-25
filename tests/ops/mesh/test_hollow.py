"""Acceptance tests of mesh.hollow (section 8.5)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call, envelope, fixture_model


def test_sphere_cavity() -> None:
    """Hollowing a sphere r 10 with wall 2 leaves a cavity of 4/3 pi 8^3 = 2144.661 within the voxel bound
    (cavity area 4 pi 8^2 x voxel/2); the outer surface keeps its name and the cavity is <feature>.inner; the solid
    is one body bounded by two shells (Euler characteristic 4, genus 1 - 4/2 = -1 in manifold3d's count)."""
    v = 0.25
    res = call("mesh.hollow", model="fixture:sphere", wall_mm=2, voxel_mm=v, feature="shell")
    exact = 4 / 3 * math.pi * 8**3
    assert exact == approx(2144.661, rel=1e-6)
    assert abs(res.data["cavity_mm3"] - exact) <= 4 * math.pi * 64 * v / 2
    out = res.models["out"]
    assert sorted(out.names.names()) == ["shell.inner", "sphere.surface"]
    assert out.bodies() == 1 and out.genus() == -1


def test_open_top_box() -> None:
    """A 10 x 20 x 30 box hollowed with wall 1 and its top open is an open-top shell: 6000 - 8 x 18 x 29 = 1824
    (as part.shell's acceptance), within the cavity area (8 x 18 + 2 x 29 x (8 + 18)) x voxel/2; one body, genus 0."""
    v = 0.25
    res = call("mesh.hollow", model="fixture:box", wall_mm=1, voxel_mm=v, open_faces="box.top")
    cavity_area = 8 * 18 + 2 * 29 * (8 + 18)
    assert abs(res.data["volume_mm3"] - 1824.0) <= cavity_area * v / 2
    out = res.models["out"]
    assert out.bodies() == 1 and out.genus() == 0


def _l_bar_depth(points: np.ndarray) -> np.ndarray:
    """Exact distance from points inside fixture:mesh_l_bar (outline (0,0) (20,0) (20,6) (6,6) (6,20) (0,20), z 0..10)
    to its surface: min(z, 10 - z, planar distance to the outline) (shapely, independent of the op's distances)."""
    import shapely

    ring = shapely.Polygon([(0, 0), (20, 0), (20, 6), (6, 6), (6, 20), (0, 20)]).exterior
    planar = shapely.distance(ring, shapely.points(points[:, :2]))
    return np.minimum(planar, np.minimum(points[:, 2], 10.0 - points[:, 2]))


def test_coarse_non_convex_walls_keep_their_thickness() -> None:
    """fixture:mesh_l_bar (20 large triangles, a reflex edge) hollowed with wall 1 at voxel 0.25: every vertex of the
    cavity lies 1 +- voxel/2 from the outer surface (exact depth above), so no wall is thinner than wall - voxel/2;
    the cavity is the inward offset by 1, 8 x 128.215 = 1025.717 (see test_offset), within its area x voxel/2.
    Negative control: distances that miss the nearest large triangle left walls of 0.27 mm."""
    v = 0.25
    res = call("mesh.hollow", model="fixture:mesh_l_bar", wall_mm=1, voxel_mm=v, feature="hol")
    out = res.models["out"]
    verts, tris, labels = out.arrays()
    inner = np.unique(tris[np.isin(labels, out.names.ids("hol.inner"))])
    depth = _l_bar_depth(np.asarray(verts, dtype=float)[inner])
    assert np.abs(depth - 1.0).max() <= v / 2
    outline = 18 * 4 * 2 - 4**2 + 1 - math.pi / 4
    area = 2 * outline + 8 * (70 + math.pi / 2)
    assert abs(res.data["cavity_mm3"] - 8 * outline) <= area * v / 2


def test_no_sliver_warning_from_the_intermediate_cavity() -> None:
    """fixture:box (10 x 20 x 30) hollowed with wall 1, its top open, at voxel 0.5: marching cubes leaves specks in
    the intermediate cavity, but they are not the user's geometry, so no W_SLIVERS_REMOVED and no "(slivers
    removed)" in the summary (the review saw 38 such warnings); the result is right: 6000 - 8 x 18 x 29 = 1824
    within the cavity area x voxel/2."""
    env = envelope("mesh.hollow", model="fixture:box", wall_mm=1, open_faces="box.top", voxel_mm=0.5)
    assert "W_SLIVERS_REMOVED" not in [w["code"] for w in env.get("warn", [])]
    assert "slivers" not in env["summary"]
    assert abs(env["data"]["volume_mm3"] - 1824.0) <= (8 * 18 + 2 * 29 * (8 + 18)) * 0.5 / 2


def test_wall_thicker_than_the_part() -> None:
    """Negative control: no point of the 10 mm cube lies 6 mm from its faces (the centre is 5 deep), so wall_mm 6
    leaves no cavity: E_GEOM_EMPTY on wall_mm (the review saw "use a smaller offset" without a parameter)."""
    with pytest.raises(CadError) as info:
        call("mesh.hollow", model="fixture:cube", wall_mm=6, voxel_mm=0.5)
    assert info.value.code == "E_GEOM_EMPTY" and info.value.param == "wall_mm" and "wall_mm" in info.value.fix


@pytest.mark.brep
@pytest.mark.parametrize("front", ["", "case::", "case@v1::"])
@pytest.mark.parametrize("face", ["top", "bottom", "side[+x]", "side[-x]", "side[+y]", "side[-y]"])
def test_the_named_face_of_an_exact_part_opens(ws: Any, face: str, front: str) -> None:
    """An exact box 40 x 24 x 10 with wall 2, opened at one face: of this face only the rim is left, its area less that of
    the opening, 2 mm smaller on every side; the other five keep their area."""
    ws.save(fixture_model("box", x_mm=40, y_mm=24, z_mm=10, kernel="brep")[0], "case", op="test", result=None)
    out = call("mesh.hollow", model="case", wall_mm=2, voxel_mm=0.5, open_faces=f"{front}box.{face}").models["out"]
    sides = {"top": (40, 24), "bottom": (40, 24), "side[+x]": (24, 10), "side[-x]": (24, 10)}
    for name in ("top", "bottom", "side[+x]", "side[-x]", "side[+y]", "side[-y]"):
        a, b = sides.get(name, (40, 10))
        area = a * b - ((a - 4) * (b - 4) if name == face else 0)
        (label,) = out.names.ids(f"box.{name}")
        assert out.face_props(label).area_mm2 == approx(area, abs=0.5 * (a + b)), name


@pytest.mark.brep
def test_open_faces_takes_faces_of_this_part_only(ws: Any) -> None:
    """An edge was read as the face with its number; a face of another part as the one that has its number here."""
    for name, z in (("case", 10), ("lid", 6)):
        ws.save(fixture_model("box", x_mm=40, y_mm=24, z_mm=z, kernel="brep")[0], name, op="test", result=None)
    for faces, code in (
        ("box.top^box.side[+x]", "E_PARAM_TYPE"),
        ("vertices(max=z)", "E_PARAM_TYPE"),
        ("all", "E_PARAM_RANGE"),  # every face is open
        ("lid::box.top", "E_PARAM_CONFLICT"),
    ):
        with pytest.raises(CadError) as info:
            call("mesh.hollow", model="case", wall_mm=2, voxel_mm=1, open_faces=faces)
        assert (info.value.code, info.value.param) == (code, "open_faces"), faces
