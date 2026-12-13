"""measure.topology acceptance (ARCHITECTURE.md 8.9): torus genus 1; a plate with 2 through holes genus 2; a hollow
sphere has 1 void; an open-top cube surface (2 triangles per face) has 4 open edges."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.ops.measure import topology as _topology  # noqa: F401 - registers measure.topology
from cad_for_ai.testing import call, envelope


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_torus_and_plate_genus(kernel: str) -> None:
    """A torus has one handle (chi = 0, genus 1); a plate with two through holes has two (chi = -2, genus 2)."""
    torus = call("measure.topology", model=f"fixture:torus:kernel={kernel}")
    assert (torus.data["genus"], torus.data["euler"], torus.data["bodies"]) == (1, 0, 1)
    plate = call("measure.topology", model=f"fixture:plate_holes:n=2,kernel={kernel}")
    assert (plate.data["genus"], plate.data["euler"]) == (2, -2)
    assert plate.data["face_types"] == {"cyl": 2, "plane": 6}


@pytest.mark.parametrize("kernel", ["mesh", pytest.param("brep", marks=pytest.mark.brep)])
def test_hollow_sphere_void(kernel: str) -> None:
    """A sphere with a concentric void: 1 body, 2 shells (chi 2 + 2 = 4), genus 0, 1 void."""
    res = call("measure.topology", model=f"fixture:hollow_sphere:kernel={kernel}")
    d = res.data
    assert (d["bodies"], d["shells"], d["euler"], d["genus"], d["voids"]) == (1, 2, 4, 0, 1)
    assert envelope("measure.topology", model=f"fixture:hollow_sphere:kernel={kernel}")["summary"] == (
        "1 body, genus 0, 1 void"
    )


def test_open_top_cube_surface() -> None:
    """A unit cube without its top as a surface, 2 triangles per face: 10 triangles (tris), 17 edges, 8 vertices
    (chi = 8 - 17 + 10 = 1), one face (all triangles unlabelled: one label group), the 4 edges round the missing
    top are open (1 boundary loop), genus (2 - 1 - 1) / 2 = 0. Negative control: the closed cube has none."""
    from cad_for_ai.kernel.surface import SurfaceModel

    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], float)
    quads = [(0, 3, 2, 1), (1, 2, 6, 5), (0, 4, 7, 3), (3, 7, 6, 2), (0, 1, 5, 4)]
    tris = [t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))]
    res = call("measure.topology", model=SurfaceModel(verts=v, tris=np.array(tris)))
    d = res.data
    assert d["open_edges"] == 4 and (d["tris"], d["edges"], d["vertices"], d["euler"]) == (10, 17, 8, 1)
    assert d["faces"] == 1
    assert d["genus"] == 0 and d["nonmanifold_edges"] == 0
    closed = call("measure.topology", model="fixture:cube")
    assert closed.data["open_edges"] == 0 and closed.data["euler"] == 2


@pytest.mark.brep
def test_brep_counts_and_face_types() -> None:
    """Bracket: 11 faces, 27 edges (the hole's seam once), 18 vertices: chi = V - E + 2F - wires = 18 - 27 + 22 - 13
    = 0, genus 1; 5 cylinders (hole and blends) and 6 planes."""
    d = call("measure.topology", model="fixture:bracket").data
    assert (d["faces"], d["edges"], d["vertices"], d["euler"], d["genus"]) == (11, 27, 18, 0, 1)
    assert d["face_types"] == {"cyl": 5, "plane": 6} and d["open_edges"] == 0


def test_named_faces_and_exact_counts() -> None:
    """faces counts named faces on every kind, as measure.summary and model.faces do: the mesh cube has 6 label
    groups (12 triangles in tris). Counts are exact: accuracy abs_count 0 (section 4.6: counts have tol 0)."""
    cube = call("measure.topology", model="fixture:cube")
    assert (cube.data["faces"], cube.data["tris"]) == (6, 12) and cube.accuracy == {"abs_count": 0.0}


@pytest.mark.brep
def test_crosscheck_compares_no_representation_counts() -> None:
    """crosscheck=true on a B-rep: its edges and vertices (bracket 27 and 18) and the tessellation's triangle edges
    and vertices differ by nature; with exact counts (abs_count 0) none is compared, so no W_CROSSCHECK_MISMATCH
    and no "(kernels disagree)" marker, while the B-rep and its tessellation agree on faces (11 named faces)."""
    import cad_for_ai

    env = cad_for_ai.call("measure.topology", crosscheck=True, model="fixture:bracket")
    assert env.ok, env.error
    assert "W_CROSSCHECK_MISMATCH" not in [w["code"] for w in env.warn]
    assert env.data["genus"] == 1 and env.data["faces"] == 11
    from cad_for_ai.kernel.convert import to_mesh
    from cad_for_ai.testing import fixture_model

    mesh = to_mesh(fixture_model("bracket", kernel="brep")[0], tol_mm=0.01, angle_deg=2.0)
    assert call("measure.topology", model=mesh).data["faces"] == 11
