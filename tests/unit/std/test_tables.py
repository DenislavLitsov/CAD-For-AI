"""Built-in tables are traceable and have exactly one record per size."""

import pytest

from cad_for_ai.core.resources import load_json
from cad_for_ai.core.schemas import problems
from cad_for_ai.lib.std.tables import table_schema


@pytest.mark.parametrize(
    "name",
    [
        "iso261",
        "iso273",
        "tap_drills",
        "din74_f",
        "din974_1",
        "heatset_generic",
        "iso4762",
        "iso4017",
        "iso7380",
        "iso10642",
        "iso4032",
        "iso4035",
        "iso7089",
        "iso7090",
        "bearings_ball",
        "timing_pulleys",
        "iso2338",
        "din6885a",
        "din471",
        "unc",
        "roller_chain_b",
        "bolt_grades",
        "sheet_gauges",
    ],
)
def test_sourced_rows(name: str) -> None:
    data = load_json("std", name)
    cols = data["cols"]
    rows = data["rows"]
    assert cols[0] in ("size", "grade", "designation", "gauge") and len(set(cols)) == len(cols)
    assert rows and len({row[0] for row in rows}) == len(rows)
    assert data["source"] and data["url"].startswith("https://")
    for row in rows:
        assert len(row) == len(cols)
        assert row[cols.index("source")] and row[cols.index("source")] in data["source"]


def test_table_formats() -> None:
    schema = table_schema()
    for data in [
        {"M6": {"pitch_mm": 1}},
        {"rows": {"M6": {"pitch_mm": 1}}},
        [{"size": "M6", "pitch_mm": 1}],
        {"cols": ["size", "pitch_mm"], "rows": [["M6", 1]]},
    ]:
        assert not problems(data, schema)
    for data in [3, {"M6": 3}, ["M6"], {"cols": ["size"], "rows": ["M6"]}]:
        assert problems(data, schema)
