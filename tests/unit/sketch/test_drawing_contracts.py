"""Verify the original drawing cases with the built-in providers and real fixtures."""

from __future__ import annotations

import math
import re
from typing import Any

import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import acceptance
from cad_for_ai.core.registry import active
from cad_for_ai.testing import call

RESERVED = (
    "draw.sheet",
    pytest.param("draw.gdt", marks=pytest.mark.brep),
    "draw.pdf",
    pytest.param("draw.auto_dims", marks=pytest.mark.brep),
)

# What a correct provider returns for each case (the values the derivations state).
PERFECT: dict[str, dict[str, Any]] = {
    "sketch.spline_fit": {"max_dev_mm": 0.0, "control_points": 2, "length_mm": math.hypot(3, 6)},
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
def test_drawing_contracts(name: str) -> None:
    """Each shipped contract retains its reference values."""
    spec = active().get(name)
    assert spec.stability == "stable"
    cases = acceptance(name)
    assert len(cases) == 1 and cases[0].derivation and cases[0].expect


@pytest.mark.parametrize("name", RESERVED)
def test_cases_pass_for_a_correct_provider(name: str) -> None:
    """A provider returning the derivation's values passes the case: the params validate against the contract,
    every model they name loads in a fresh workspace (fixtures, no workspace names), and each expected value has
    its metric's type (True for a bool metric, not 1.0) and matches within its relative tolerance."""
    spec = active().get(name)
    (case,) = acceptance(name)
    props = spec.params_schema["properties"]
    models = [k for k in case.params if set((props[k].get("x-ref") or {}).get("kinds", ())) - {"file", "outfile"}]
    res = call(name, **case.params)
    for key in models:
        kinds = {key: Ctx(op=name).load(case.params[key]).kind}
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
    for name in ("sketch.spline_fit", "draw.sheet", "draw.pdf"):
        active().get(name)
    (case,) = acceptance("sketch.spline_fit")
    assert active().get("sketch.spline_fit").stability == "stable"
    assert call("sketch.spline_fit", **case.params).data == pytest.approx(PERFECT["sketch.spline_fit"])
    assert case.expect["length_mm"][0] == pytest.approx((3**2 + 6**2) ** 0.5, abs=5e-4)
    (sheet,) = acceptance("draw.sheet")
    assert (sheet.expect["sheet_mm[0]"][0], sheet.expect["sheet_mm[1]"][0]) == (420.0, 297.0)
    (pdf,) = acceptance("draw.pdf")
    assert pdf.expect["page_mm[0]"][0] * 72 / 25.4 == pytest.approx(595.28, abs=5e-3)
    assert pdf.expect["page_mm[1]"][0] * 72 / 25.4 == pytest.approx(841.89, abs=5e-3)
