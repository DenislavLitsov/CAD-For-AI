"""Acceptance tests of mesh.smooth (section 8.5): Taubin keeps volume, pins kept faces, reduces noise."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call, envelope, fixture_model


def test_taubin_keeps_volume_and_pins() -> None:
    """Taubin's lambda/mu pair (0.5, -0.53) does not shrink: a UV sphere r 10 changes volume by < 0.5 % in 5 passes;
    on a refined box with the top kept, every vertex of box.top keeps its exact position."""
    res = call("mesh.smooth", model="fixture:sphere", iterations=5)
    assert abs(res.data["volume_delta_pct"]) < 0.5 and res.data["tris"] == 5040
    box = call("mesh.remesh", model="fixture:box", edge_mm=3).models["out"]
    res = call("mesh.smooth", model=box, iterations=3, keep="box.top")
    before_v, before_t, before_l = box.arrays()
    top = np.unique(before_t[before_l == box.names.ids("box.top")[0]])
    top_pts = {tuple(np.round(p, 12)) for p in before_v[top]}
    after_v, _, _ = res.models["out"].arrays()
    after_pts = {tuple(np.round(p, 12)) for p in after_v}
    assert top_pts <= after_pts
    assert res.data["max_move_mm"] > 0


def test_noisy_sphere_gets_rounder() -> None:
    """A sphere r 10 with every vertex moved radially by a fixed +-0.2 mm pattern: 10 Taubin passes bring the spread
    of the vertex radii (standard deviation, 0.2 before) below half of it."""
    sphere, _ = fixture_model("sphere")
    centre = np.array([0.0, 0.0, 10.0])

    def bumpy(p: np.ndarray) -> np.ndarray:
        d = p - centre
        r = np.linalg.norm(d, axis=1)
        sign = np.where((np.floor(p[:, 0] * 3) + np.floor(p[:, 1] * 3) + np.floor(p[:, 2] * 3)) % 2 == 0, 1.0, -1.0)
        return centre + d / r[:, None] * (r + 0.2 * sign)[:, None]

    noisy = sphere.warp(bumpy)
    v0 = noisy.arrays()[0]
    res = call("mesh.smooth", model=noisy, iterations=10)
    v1 = res.models["out"].arrays()[0]
    spread0 = np.linalg.norm(v0 - centre, axis=1).std()
    spread1 = np.linalg.norm(v1 - centre, axis=1).std()
    assert spread0 > 0.15 and spread1 < 0.5 * spread0


def test_normals_method() -> None:
    """method=normals refines a 32-segment cylinder into its smooth surface through the original vertices: more
    triangles, the flat ends kept flat (edges sharper than 60 deg stay sharp) and the volume moving toward the true
    cylinder pi r^2 h from the inscribed 32-gon prism; keep is E_PARAM_CONFLICT with this method."""
    import math

    model, _ = fixture_model("cylinder", r_mm=5, h_mm=20, segments=32)
    res = call("mesh.smooth", model=model, method="normals")
    prism = model.volume_mm3()
    true = math.pi * 25 * 20
    out = res.models["out"]
    assert out.tris() > model.tris()
    assert prism < out.volume_mm3() <= true * 1.001
    lo, hi = out.bbox()
    assert abs(lo[2]) < 1e-6 and abs(hi[2] - 20.0) < 1e-6
    with pytest.raises(CadError) as info:
        call("mesh.smooth", model=model, method="normals", keep="cylinder.top")
    assert info.value.code == "E_PARAM_CONFLICT"


def test_normals_reports_how_far_the_surface_moved() -> None:
    """method=normals keeps the original vertices but bulges the surface between them: on an 8-segment sphere r 10
    the new vertices lie up to about 1.5 mm off the old facets, and max_move_mm is the largest distance of a new
    vertex from the old surface, equal to the brute-force minimum over every old triangle (the review saw 0)."""
    from cad_for_ai.lib.meshops.decimate import point_triangle_distance

    old = call("mesh.primitive", shape="sphere", r_mm=10, segments=8).models["out"]
    res = call("mesh.smooth", model=old, method="normals")
    ov, ot, _ = old.arrays()
    ot = ot.astype(np.int64)
    nv, _, _ = res.models["out"].arrays()
    a, b, c = ov[ot[:, 0]], ov[ot[:, 1]], ov[ot[:, 2]]
    brute = max(float(point_triangle_distance(np.repeat(p[None], len(ot), 0), a, b, c).min()) for p in nv)
    assert brute > 1.0 and res.data["max_move_mm"] == approx(brute, abs=1e-9)


def test_volume_change_check_warns_on_coarse_meshes() -> None:
    """Taubin smoothing of fixture:box (12 triangles: every vertex is a corner) shrinks it by far more than 2 %
    (the review saw -93 %), so the check mesh.volume_change_pct warns (verdict warn); on the dense fixture:sphere
    (5040 triangles) 5 passes change the volume by less than 2 % and the check passes."""
    res = call("mesh.smooth", model="fixture:box")
    (check,) = res.checks
    assert check.id == "mesh.volume_change_pct" and check.value == approx(abs(res.data["volume_delta_pct"]))
    assert res.data["volume_delta_pct"] < -2.0
    env = envelope("mesh.smooth", model="fixture:box")
    assert env["verdict"] == "warn"
    env = envelope("mesh.smooth", model="fixture:sphere")
    assert env["verdict"] == "pass" and abs(env["data"]["volume_delta_pct"]) < 2.0


@pytest.mark.brep
@pytest.mark.parametrize("front", ["", "pin::", "pin@v1::"])
@pytest.mark.parametrize(("face", "z"), [("bottom", 0.0), ("top", 20.0)])
def test_the_named_end_of_an_exact_part_stays(ws: Any, front: str, face: str, z: float) -> None:
    """An exact cylinder r 10 x 20: the kept end stays flat at its height with its rim at r 10, and the other one moves."""
    ws.save(fixture_model("cylinder", r_mm=10, h_mm=20, kernel="brep")[0], "pin", op="test", result=None)
    res = call("mesh.smooth", model="pin", iterations=3, keep=f"{front}cylinder.{face}")
    verts, tris, labels = res.models["out"].arrays()
    ends = {
        name: verts[np.unique(tris[labels == res.models["out"].names.ids(f"cylinder.{name}")[0]])]
        for name in ("top", "bottom")
    }
    kept, free = ends.pop(face), next(iter(ends.values()))
    assert np.abs(kept[:, 2] - z).max() < 1e-9 and np.hypot(kept[:, 0], kept[:, 1]).max() == approx(10, abs=1e-6)
    assert np.abs(free[:, 2] - (20.0 - z)).max() > 0.1


@pytest.mark.brep
def test_keep_takes_faces_and_all_is_every_face(ws: Any) -> None:
    """keep=all kept nothing, because it selects the body; an edge was read as the face with its number."""
    box = call("mesh.remesh", model="fixture:box", edge_mm=3).models["out"]
    assert call("mesh.smooth", model=box, iterations=3).data["max_move_mm"] > 0.1
    for every in ("all", "faces(all)", "bodies()"):
        assert call("mesh.smooth", model=box, iterations=3, keep=every).data["max_move_mm"] == 0
    for keep in ("box.top^box.side[+x]", "vertices(max=z)"):
        with pytest.raises(CadError) as info:
            call("mesh.smooth", model=box, iterations=3, keep=keep)
        assert (info.value.code, info.value.param) == ("E_PARAM_TYPE", "keep")
