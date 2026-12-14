"""Sourced dimensions, property classes and the three supported data plugin formats."""

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, table


def test_grade() -> None:
    data = call("std.lookup", table="bolt_grades", key="8.8").data
    assert data["row"]["proof_mpa"] == 580 and "898-1:2013" in data["source"]
    assert call("std.lookup", table="bolt_grades", key="8.8>16").data["row"]["proof_mpa"] == 600
    stainless = call("std.lookup", table="bolt_grades", key="A2-70").data
    assert stainless["row"]["proof_mpa"] == 450 and "3506-1:2020" in stainless["source"]


def test_tables_and_keys() -> None:
    gauge = call("std.lookup", table="sheet_gauges", key="16").data["row"]
    assert gauge["steel_mm"] == 1.518 and gauge["aluminium_mm"] == 1.291
    head = call("std.lookup", table="ISO 4762", key="M4").data["row"]
    assert head["head_d_mm"] == 7 and head["head_h_mm"] == 4
    rows = call("std.lookup", table="iso261").data["rows"]
    assert rows["cols"][0] == "size"
    assert ["M6", 6, 1, [0.75]] == next(r[:4] for r in rows["rows"] if r[0] == "M6")


@pytest.mark.parametrize(
    "data",
    [
        {"M4": {"d_mm": 4}},
        {"source": "vendor", "rows": {"M4": {"d_mm": 4}}},
        [{"size": "M4", "d_mm": 4}],
        {"cols": ["size", "d_mm"], "rows": [["M4", 4]]},
    ],
)
def test_plugin_formats(data) -> None:
    with table("x_test", data):
        assert call("std.lookup", table="x_test", key="M4").data["row"]["d_mm"] == 4
        assert call("std.lookup", table="x_test").data["rows"]["rows"] == [["M4", 4]]


def test_missing_row_or_table() -> None:
    for name, key in [("iso4762", "M0"), ("iso4762", "source"), ("iso4763", None)]:
        with pytest.raises(CadError) as err:
            call("std.lookup", table=name, key=key)
        assert err.value.code == "E_REF_NOT_FOUND"
    with pytest.raises(CadError) as err:
        call("std.lookup", table="../iso4762")
    assert err.value.code == "E_REF_SYNTAX"


def test_invalid_columns() -> None:
    with table("x_invalid", {"cols": ["size", "d_mm"], "rows": [["M4"]]}):
        with pytest.raises(CadError) as err:
            call("std.lookup", table="x_invalid")
        assert err.value.code == "E_SCHEMA_INVALID"
