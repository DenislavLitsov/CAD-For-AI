"""The reserved contracts of the sketch and draw namespaces (work_packages.json "reserved"): registered as planned
interfaces with one analytic acceptance case each; calling them gives E_NOT_IMPLEMENTED; every case can pass for
a correct provider in a fresh workspace (its models are fixtures, its expected values have the metric's type)."""

from __future__ import annotations

import math
import re
from typing import Any

import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import acceptance
from cad_for_ai.core.registry import active
from cad_for_ai.testing import call, stub_op

RESERVED = ("draw.sheet", "draw.gdt", "draw.pdf", "draw.auto_dims")

# What a correct provider returns for each case (the values the derivations state).
PERFECT: dict[str, dict[str, Any]] = {
    "sketch.spline_fit": {"max_dev_mm": 0.0, "control_points": 2, "length_mm": math.hypot(3, 6)},
    "draw.sheet": {"sheet_mm": [420.0, 297.0], "scale": 1.0},
    "draw.gdt": {"frames": {"cols": ["kind", "value_mm", "ref"], "rows": [["flatness", 0.05, "plate.end"]]}},
    "draw.pdf": {"pages": 1, "page_mm": [210.0, 297.0], "bytes": 1200},
    "draw.auto_dims": {
        "dims": {
            "cols": ["kind", "value_mm"],
            "rows": [
                ["width", 60.0],
                ["height", 40.0],
                ["diameter", 10.0],
                ["x", 15.0],
                ["y", 0.0],
                ["thickness", 8.0],
            ],
        },
        "fully_dimensioned": True,
    },
}


def _at(data: Any, path: str) -> Any:
    """The value at a case path ("pages", "sheet_mm[1]", "dims[0].value_mm"); tables are read by row."""
    node = data
    for part in path.split("."):
        key, idx = re.fullmatch(r"([A-Za-z_]\w*)((?:\[\d+\])*)", part).groups()  # type: ignore[union-attr]
        node = node[key]
        for i in map(int, re.findall(r"\[(\d+)\]", idx)):
            node = dict(zip(node["cols"], node["rows"][i], strict=True)) if isinstance(node, dict) else node[i]
    return node


@pytest.mark.parametrize("name", RESERVED)
def test_reserved_contracts(name: str) -> None:
    """Each contract is planned, has an acceptance case with a derivation, and answers E_NOT_IMPLEMENTED."""
    spec = active().get(name)
    assert spec.stability == "planned"
    cases = acceptance(name)
    assert len(cases) == 1 and cases[0].derivation and cases[0].expect
    with pytest.raises(CadError) as err:
        call(name, **cases[0].params)
    assert err.value.code == "E_NOT_IMPLEMENTED"


@pytest.mark.parametrize("name", RESERVED)
def test_cases_pass_for_a_correct_provider(name: str) -> None:
    """A provider returning the derivation's values passes the case: the params validate against the contract,
    every model they name loads in a fresh workspace (fixtures, no workspace names), and each expected value has
    its metric's type (True for a bool metric, not 1.0) and matches within its relative tolerance."""
    spec = active().get(name)
    (case,) = acceptance(name)
    props = spec.params_schema["properties"]
    models = [k for k in case.params if set((props[k].get("x-ref") or {}).get("kinds", ())) - {"file", "outfile"}]
    kinds: dict[str, str] = {}

    def provider(**params: Any) -> dict[str, Any]:
        for key in models:  # a detached Ctx loads fixtures; a workspace name would raise
            kinds[key] = Ctx(op=name).load(params[key]).kind
        return PERFECT[name]

    with stub_op(name, fn=provider):
        res = call(name, **case.params)
    for key in models:
        assert str(case.params[key]).startswith("fixture:") and kinds[key] in props[key]["x-ref"]["kinds"], key
    for path, (value, rel) in case.expect.items():
        metric = spec.returns[re.split(r"[.\[]", path, maxsplit=1)[0]]
        actual = _at(res.data, path)
        if metric.unit == "bool" or not isinstance(value, (int, float)):
            assert isinstance(value, (bool, str)) and actual == value, path
        else:
            assert abs(actual - value) <= (rel * abs(value) if value else rel), path


def test_spline_fit_case() -> None:
    """sketch.spline_fit's case: 4 collinear points (0,1) .. (3,7) fit a line exactly; its length sqrt(3^2 + 6^2)."""
    (case,) = acceptance("sketch.spline_fit")
    assert active().get("sketch.spline_fit").stability == "stable"
    assert call("sketch.spline_fit", **case.params).data == pytest.approx(PERFECT["sketch.spline_fit"])
    assert case.expect["length_mm"][0] == pytest.approx((3**2 + 6**2) ** 0.5, abs=5e-4)
    (sheet,) = acceptance("draw.sheet")
    assert (sheet.expect["sheet_mm[0]"][0], sheet.expect["sheet_mm[1]"][0]) == (420.0, 297.0)
    (pdf,) = acceptance("draw.pdf")
    assert pdf.expect["page_mm[0]"][0] * 72 / 25.4 == pytest.approx(595.28, abs=5e-3)
    assert pdf.expect["page_mm[1]"][0] * 72 / 25.4 == pytest.approx(841.89, abs=5e-3)
