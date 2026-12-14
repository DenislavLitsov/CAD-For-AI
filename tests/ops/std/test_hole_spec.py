"""Standard drills and recessed heads, including the dimensions consumed by part.hole and generators."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, table


def test_clearance_series() -> None:
    for size, diameters in (("M3", (3.2, 3.4, 3.6)), ("M6", (6.4, 6.6, 7)), ("M8", (8.4, 9.0, 10.0))):
        for fit, diameter in zip(("fine", "medium", "coarse"), diameters):
            assert call("std.hole_spec", size=size, fit=fit).data == {"diameter_mm": diameter}
    assert call("std.hole_spec").data["diameter_mm"] == 6.6


def test_tap_drills() -> None:
    # The tabulated M8 and M12 drills differ from the unrounded nominal diameter minus pitch.
    for size, drill in [("m2.5", 2.05), (" M3 ", 2.5), ("M6", 5), ("M8", 6.8), ("M12", 10.2)]:
        result = call("std.hole_spec", kind="tap", size=size)
        assert result.data == {"diameter_mm": drill, "tap_drill_mm": drill}


def test_recesses() -> None:
    counterbore = call("std.hole_spec", kind="cbore", fit="fine").data
    assert counterbore == {"diameter_mm": 6.4, "cbore_d_mm": 11, "cbore_depth_mm": 6.4}
    countersink = call("std.hole_spec", kind="csk", size="M4").data
    assert countersink == {"diameter_mm": 4.5, "csk_d_mm": 9.2, "csk_angle_deg": 90}
    assert countersink == call("std.hole_spec", kind="csk", size="M4", head="iso 10642").data
    with pytest.raises(CadError) as err:
        call("std.hole_spec", kind="csk", head="ISO4762")
    assert err.value.param == "head" and err.value.retry == {"head": "ISO10642"}


def test_heatset() -> None:
    result = call("std.hole_spec", kind="heatset", size="M3")
    assert result.data == {"diameter_mm": 4, "heatset_d_mm": 4, "heatset_depth_mm": 6.7}


@pytest.mark.parametrize(("size", "kind"), [("M9", "cbore"), ("M8", "heatset"), ("M6x0.75", "tap"), ("", "clearance")])
def test_unlisted_size_has_alternatives(size: str, kind: str) -> None:
    with pytest.raises(CadError) as err:
        call("std.hole_spec", size=size, kind=kind)
    assert err.value.code == "E_PARAM_RANGE" and err.value.param == "size"
    assert "M6" in err.value.allowed


def test_table_overrides_are_checked() -> None:
    with table("iso273", {"M6": {"medium_mm": 6.7}}):
        assert call("std.hole_spec").data["diameter_mm"] == 6.7
    for bad in (None, -1, True, "6.7"):
        with table("iso273", {"M6": {"medium_mm": bad}}), pytest.raises(CadError) as err:
            call("std.hole_spec")
        assert err.value.code == "E_SCHEMA_INVALID" and "medium_mm" in err.value.msg
    with table("iso273", {"M6": {"medium_mm": 14}}):
        for kind in ("cbore", "csk"):
            with pytest.raises(CadError) as err:
                call("std.hole_spec", kind=kind)
            assert err.value.code == "E_SCHEMA_INVALID"
