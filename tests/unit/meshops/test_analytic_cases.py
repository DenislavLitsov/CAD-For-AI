"""The original analytic contracts of the mesh and signed-field operations remain executable."""

from __future__ import annotations

import pytest

from cad_for_ai.core.op import acceptance
from cad_for_ai.core.registry import active
from cad_for_ai.testing import approx, call, fixture_model

IMPLEMENTED = ("mesh.retopology", "mesh.boolean_exact", "sdf.from_mesh_blend")


@pytest.mark.parametrize("name", IMPLEMENTED)
def test_original_case_matches_the_builtin(name: str) -> None:
    spec = active().get(name)
    assert spec.stability == "stable"
    cases = acceptance(name)
    assert cases and all(c.derivation and c.expect for c in cases)
    result = call(name, **dict(cases[0].params))
    for key, (value, rel) in cases[0].expect.items():
        assert result.data[key] == pytest.approx(value, abs=rel * (abs(value) or 1))


def test_boolean_exact_case_fixture() -> None:
    """fixture:mesh_cube_shifted (fixture:cube moved 5 in x) overlaps fixture:cube by 5 x 10 x 10, so the case's
    expected cut volume is 10 x 10 x 5 = 500; mesh.boolean (floating point) agrees to 1e-9."""
    shifted, exact = fixture_model("mesh_cube_shifted", dx_mm=5)
    assert exact["cube_minus_this_mm3"] == 500.0 and shifted.bbox() == ((0.0, -5.0, 0.0), (10.0, 5.0, 10.0))
    res = call("mesh.boolean", a="fixture:cube", b="fixture:mesh_cube_shifted:dx_mm=5", op="cut")
    assert res.data["volume_mm3"] == approx(500.0)


def test_retopology_case_bounds_the_deviation() -> None:
    """The work package's case for mesh.retopology asks for the area within 0.5 % of 4 pi 10^2 = 1256.637 and
    max_dev_mm <= 0.05: Case.expect holds both, the deviation as 0.025 with relative tolerance 1 (0 .. 0.05)."""
    (case,) = acceptance("mesh.retopology")
    assert case.expect["area_mm2"] == (approx(1256.637, abs=5e-4), 0.005)
    value, rel = case.expect["max_dev_mm"]
    assert value * (1 - rel) == 0.0 and value * (1 + rel) == approx(0.05)
