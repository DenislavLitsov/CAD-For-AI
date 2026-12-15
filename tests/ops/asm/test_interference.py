"""Analytic gaps and overlaps of placed solids."""

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
from cad_for_ai.testing import call, fixture_model


def _boxes(size: int = 10, shift: float = 9, kernel: str = "mesh") -> AsmModel:
    a, _ = fixture_model("cube", size_mm=10, kernel=kernel)
    b, _ = fixture_model("cube", size_mm=size, kernel=kernel)
    place = np.eye(4)
    place[0, 3] = shift
    return AsmModel(
        parts={"a": PartRef(a.version_hash(), "a"), "b": PartRef(b.version_hash(), "b")},
        placements={"b": place},
        joints=(Joint("slide", "prismatic", "a", "b", (0, 0, 0), (1, 0, 0)),),
    ).with_parts({"a": a, "b": b})


def test_pair_volume_and_distance() -> None:
    asm = _boxes()
    result = call("asm.interference", asm=asm, pairs=[["b", "a"], ["a", "b"]])
    assert result.data["pairs"]["rows"] == [["b", "a", 0, pytest.approx(100)]]
    assert result.data["max_overlap_mm3"] == pytest.approx(100)
    far = call("asm.interference", asm=asm, pose={"slide": "2 cm"}, search_mm=1)
    assert far.data["min_gap_mm"] == pytest.approx(19)
    assert far.data["max_overlap_mm3"] == 0


def test_containment_and_touch() -> None:
    inside = call("asm.interference", asm=_boxes(size=2, shift=0))
    assert inside.data["max_overlap_mm3"] == pytest.approx(8)
    assert inside.data["min_gap_mm"] == 0
    touch = call("asm.interference", asm=_boxes(shift=10))
    assert touch.data["min_gap_mm"] == 0 and touch.data["max_overlap_mm3"] == 0


def test_contact_roundoff_preserves_resolvable_clearances(monkeypatch) -> None:
    from cad_for_ai.lib.kin import sweep

    for cutoff in (1, 250_000):
        monkeypatch.setattr(sweep, "_DENSE", cutoff)
        gap = call("asm.interference", asm=_boxes(shift=10 + 1e-10)).data["min_gap_mm"]
        assert gap == pytest.approx(1e-10, abs=1e-14)
    small = np.array([[-0.001] * 3, [0.001] * 3])
    assert sweep._contact_gap(1e-15, small, small) == 1e-15
    far = small + 1e10
    assert sweep._contact_gap(1e-7, far, far) == 1e-7


@pytest.mark.brep
def test_brep_tolerance() -> None:
    result = call("asm.interference", asm=_boxes(kernel="brep"))
    assert result.method == "tess" and result.accuracy["abs_mm"] > 0
    assert result.data["max_overlap_mm3"] == pytest.approx(100)


@pytest.mark.parametrize("pairs", [[], [["a"]], [["a", "a"]], [["a", "z"]]])
def test_bad_pairs(pairs: list) -> None:
    with pytest.raises(CadError) as err:
        call("asm.interference", asm=_boxes(), pairs=pairs)
    assert err.value.code == "E_PARAM_RANGE"
