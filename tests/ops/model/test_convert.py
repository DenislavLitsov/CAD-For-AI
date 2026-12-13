"""Acceptance tests of model.convert (sections 2.4 and 8.5)."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.testing import approx, call


@pytest.mark.brep
def test_brep_sphere_to_mesh_keeps_volume_and_names() -> None:
    """A B-rep sphere r 10 tessellated at 0.01 mm: |volume_delta_pct| <= 0.2 (the inscribed mesh loses about
    3 x chord / r = 0.3 % at worst; 2.4 reports the measured value), max_dev_mm <= the chord tolerance, and every
    triangle keeps the B-rep face name sphere.surface."""
    res = call("model.convert", model="fixture:sphere:kernel=brep", to="mesh", tol_mm=0.01)
    assert abs(res.data["volume_delta_pct"]) <= 0.2
    assert res.data["chord_tol_mm"] == approx(0.01)
    assert res.data["max_dev_mm"] <= res.data["chord_tol_mm"] * 1.01
    assert res.models["out"].names.names() == ["sphere.surface"]
    assert res.method == "tess" and res.accuracy["abs_mm"] == approx(0.01)


@pytest.mark.brep
def test_mesh_to_faceted_brep_and_back() -> None:
    """fixture:cube (12 triangles) becomes a faceted B-rep of 6 merged planar faces with the same volume
    (delta 0 %), named after the mesh labels; converting it back gives V 1000 again."""
    res = call("model.convert", model="fixture:cube", to="brep")
    assert res.data["faces"] == 6 and res.data["volume_delta_pct"] == approx(0.0, abs=1e-9)
    brep = res.models["out"]
    assert brep.kind == "brep" and brep.meta["faceted"] is True
    assert sorted(brep.names.names()) == sorted(
        ["cube.top", "cube.bottom", "cube.side[+x]", "cube.side[-x]", "cube.side[+y]", "cube.side[-y]"]
    )
    back = call("model.convert", model=brep, to="mesh")
    assert back.models["out"].volume_mm3() == approx(1000.0, rel=1e-9)


def test_noop_and_mismatch() -> None:
    """A mesh converted to a mesh is returned as it is (delta 0); a sketch is E_KERNEL_MISMATCH (negative control)."""
    res = call("model.convert", model="fixture:cube", to="mesh")
    assert res.data["volume_delta_pct"] == 0.0 and res.data["faces"] == 6 and res.data["tris"] == 12
    sk = SketchModel(entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": 3}])
    with pytest.raises(CadError) as info:
        call("model.convert", model=sk, to="mesh")
    assert info.value.code == "E_KERNEL_MISMATCH"


@pytest.mark.brep
def test_primitives_on_curved_regions_is_not_implemented() -> None:
    """Negative control: method=primitives fits planes only so far (core kernel.convert gap), so a mesh with a
    curved region (fixture:sphere) is E_NOT_IMPLEMENTED (exit 7) with the retry method=faceted, not a silently
    faceted B-rep; a mesh of planes only (fixture:cube) converts with 6 faces."""
    with pytest.raises(CadError) as info:
        call("model.convert", model="fixture:sphere", to="brep", method="primitives")
    assert info.value.code == "E_NOT_IMPLEMENTED" and info.value.retry == {"method": "faceted"}
    res = call("model.convert", model="fixture:cube", to="brep", method="primitives")
    assert res.data["faces"] == 6
