"""The reserved contracts of WP-mesh (ops/mesh/planned.py, ops/sdf/planned.py): registered as planned, each with an
analytic acceptance case, and E_NOT_IMPLEMENTED (exit 7) when called."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError, exit_for
from cad_for_ai.core.op import acceptance
from cad_for_ai.core.registry import active
from cad_for_ai.testing import approx, call, fixture_model

RESERVED = ("mesh.retopology", "mesh.boolean_exact", "sdf.from_mesh_blend")


@pytest.mark.parametrize("name", RESERVED)
def test_reserved_contract_is_planned(name: str) -> None:
    """Each contract is registered with stability planned and at least one Case with a derivation; calling it with
    its own case parameters raises E_NOT_IMPLEMENTED naming the plugin command."""
    spec = active().get(name)
    assert spec.stability == "planned"
    cases = acceptance(name)
    assert cases and all(c.derivation and c.expect for c in cases)
    with pytest.raises(CadError) as info:
        call(name, **dict(cases[0].params))
    assert info.value.code == "E_NOT_IMPLEMENTED" and exit_for("E_NOT_IMPLEMENTED") == 7
    assert f"--implements {name}" in info.value.fix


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
