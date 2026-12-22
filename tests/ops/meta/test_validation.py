"""Acceptance tests of meta.validation (section 8.16): an op's examples re-run against their expectations, the
negative control of the validation.failed check (a wrong expectation fails, the repaired one passes), planned ops
listing their acceptance cases, and skipped rows for missing tools.

Expected values: the test ops return 6.0 = 2 x 3 (a closed form); meta.units returns 0.25 x 25.4 = 6.35.
"""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Case, Example, Metric, interface, op
from cad_for_ai.core.types import Length, PosLength
from cad_for_ai.testing import call, envelope


def test_table_cells_use_the_same_paths_in_meta_and_contracts():
    from cad_for_ai.ops.meta.validation import _at
    from cad_for_ai.plugins.contract import resolve_path

    data = {"rows": {"cols": ["angle_deg", "position_mm"], "rows": [[0, [1, 2, 3]], [90, [8, 0, 4]]]}}
    for path, value in [
        ("rows[0][0]", 0),
        ("data.rows[1].angle_deg", 90),
        ("rows[1][1]", [8, 0, 4]),
        ("rows[1][1][2]", 4),
        ("rows[0].position_mm[2]", 3),
    ]:
        assert _at(data, path) == resolve_path(data, path) == value
    for path in ("rows[0][2]", "rows[2][0]", "rows[0][1][-1]", "rows[0].position_mm[1]junk", "rows.0"):
        assert _at(data, path) is None
        with pytest.raises(KeyError):
            resolve_path(data, path)


@op(
    "x.valtest.bad",
    version="0.1.0",
    returns={"area_mm2": Metric("mm2", "a x b")},
    examples=[Example({"a_mm": 2.0, "b_mm": 3.0}, expect={"area_mm2": (7.0, 1e-6)})],
)
def bad(a_mm: Length, b_mm: Length) -> dict:
    """A rectangle's area whose example expects the wrong value (test op).

    Args:
        a_mm: one side.
        b_mm: the other side.
    """
    return {"area_mm2": a_mm * b_mm}


@op(
    "x.valtest.good",
    version="0.1.0",
    returns={"area_mm2": Metric("mm2", "a x b")},
    examples=[Example({"a_mm": 2.0, "b_mm": 3.0}, expect={"area_mm2": (6.0, 1e-6)})],
)
def good(a_mm: Length, b_mm: Length) -> dict:
    """A rectangle's area whose example expects 2 x 3 = 6 (test op).

    Args:
        a_mm: one side.
        b_mm: the other side.
    """
    return {"area_mm2": a_mm * b_mm}


@op(
    "x.valtest.tooled",
    version="0.1.0",
    returns={"area_mm2": Metric("mm2", "a x b")},
    requires=("tool:valtest_absent_program",),
    examples=[Example({"a_mm": 2.0}, expect={"area_mm2": (4.0, 1e-6)})],
)
def tooled(a_mm: Length) -> dict:
    """A square's area that needs an external program nobody has (test op).

    Args:
        a_mm: the side.
    """
    return {"area_mm2": a_mm * a_mm}


@op(
    "x.valtest.table",
    version="0.1.0",
    returns={
        "layers": Metric("table", "layer and count per layer", shape="table"),
        "offset_mm": Metric("mm", "an offset pair", shape="vec2"),
        "label": Metric("str", "a word"),
    },
    examples=[
        Example(
            {"n": 3},
            expect={"layers[1].count": (2.0, 0.0), "offset_mm": ([0.0, 1.0], 0.0), "label": ("three", 0.0)},
        )
    ],
)
def table(n: int) -> dict:
    """Counts per layer as a table, an offset pair and a word (test op).

    Args:
        n: number of layers.
    """
    return {
        "layers": {"cols": ["layer", "count"], "rows": [[k, k + 1] for k in range(n)]},
        "offset_mm": (0.0, 1.0),
        "label": "three",
    }


@interface(
    "x.valtest.planned",
    version="0.1.0",
    returns={
        "frames": Metric("table", "kind and value_mm per frame", shape="table"),
        "gap_mm": Metric("mm", "space left"),
    },
    acceptance=[
        Case(
            params={"value_mm": 0.05},
            expect={"frames[0].value_mm": (0.05, 0.01), "frames[0].kind": ("flatness", 0.0), "gap_mm": (0.0, 0.01)},
            derivation="one flatness frame echoes its value and leaves no gap (test interface)",
        )
    ],
)
def planned(value_mm: PosLength) -> None:
    """A reserved contract whose case expects text and a zero (test interface).

    Args:
        value_mm: the frame's tolerance value.
    """


@op("x.valtest.noassert", version="0.1.0", returns={"count": Metric("count", "one row")}, examples=[Example({})])
def noassert() -> dict:
    """Return one row without an expected value."""
    return {"count": 1}


@op(
    "x.valtest.broken",
    version="0.1.0",
    returns={"count": Metric("count", "one row")},
    examples=[Example({}, expect={"count": (1, 0)})],
)
def broken() -> dict:
    """An installed tool that fails during validation."""
    raise CadError("E_TOOL_FAILED", "The program failed.", "Read the tool log.")


def test_examples_rerun_against_expectations() -> None:
    """Check a real length conversion and the canonical unit of torque."""
    env = envelope("meta.validation", op="meta.units")
    assert env["verdict"] == "pass"
    data = call("meta.validation", op="meta.units").data
    assert data["stability"] == "stable"
    assert "tests/ops/meta/test_units.py::test_inch_to_mm" in data["validated_by"]
    rows = data["rows"]["rows"]
    assert len(rows) == 3 and rows[0][0] == "example[0] canonical_value"
    assert rows[0][2] == pytest.approx(6.35) and rows[0][4] == "pass"
    assert data["failed"] == 0
    assert data["evaluated"] == 3 and data["skipped"] == 0
    assert rows[1][2] == "nmm" and rows[2][2] == "torque"


def test_prepared_examples_do_not_reuse_or_replace_caller_state(ws) -> None:
    from cad_for_ai.testing import fixture_model

    block, _ = fixture_model("box")
    ws.save(block, "reviewed", op="test", result=None)
    ws.set_baseline("nominal", "r:12345678")
    for _ in range(2):
        for name in ("model.info", "design.run"):
            result = call("meta.validation", op=name)
            assert result.verdict == "pass" and result.data["failed"] == 0
            assert result.data["rows"]["rows"]
            assert all(row[-1] == "pass" for row in result.data["rows"]["rows"])
        assert ws.resolve("reviewed").version == 1
        assert ws.load("reviewed").version_hash() == block.version_hash()
        assert ws.baselines() == {"nominal": "r:12345678"}
        assert not list((ws.state / "runs").glob("*/run.json"))


def test_failed_example_setup_stops_before_the_target(ws) -> None:
    from cad_for_ai.plugins.contract import run_example, spec_of

    record = run_example(
        spec_of("model.info"),
        {"model": "fixture:cube"},
        workspace=ws.root,
        setup=({"op": "model.tag", "params": {"model": "fixture:cube"}},),
    )
    assert not record.env.ok and record.env.error.code == "E_PARAM_MISSING"
    assert "example setup 1 (model.tag)" in record.env.error.msg


def test_wrong_expectation_fails_and_repaired_passes() -> None:
    """Negative control of validation.failed: the bad op's example expects 7 but 2 x 3 = 6 -> fail, failed 1; the
    repaired op expects 6 -> pass, failed 0."""
    bad_env = envelope("meta.validation", op="x.valtest.bad")
    assert bad_env["verdict"] == "fail"
    assert bad_env["data"]["failed"] == 1
    assert bad_env["data"]["rows"]["rows"][0][2:] == [6, 1e-6, "fail"]
    good_env = envelope("meta.validation", op="x.valtest.good")
    assert good_env["verdict"] == "pass" and good_env["data"]["failed"] == 0


@pytest.mark.brep
def test_heatmap_replays_its_original_limits() -> None:
    env = envelope("meta.validation", op="view.heatmap")
    data = env["data"]
    assert data["stability"] == "stable"
    rows = data["rows"]["rows"]
    assert {r[0].split()[-1] for r in rows} == {"value_min", "value_max"}
    assert all(
        r[1] == 2 and r[2] == pytest.approx(2, abs=0.1) and r[3] == pytest.approx(0.1) and r[4] == "pass" for r in rows
    )
    assert env["verdict"] == "pass"


def test_tables_pairs_and_text_are_read_as_the_contract_kit_reads_them() -> None:
    """Expectation paths index {cols, rows} tables by row and read the record (layers[1].count: the row [1, 2], count
    = 1 + 1 = 2), a pair compares equal as a list ((0, 1) -> [0, 1]) and text compares equal ("three"): three passing
    rows, as the contract kit judges examples (gcode.seams' seams[0].count and measure.ray's hits[0].distance_mm
    are such paths)."""
    data = call("meta.validation", op="x.valtest.table").data
    rows = data["rows"]["rows"]
    assert [r[0] for r in rows] == ["example[0] layers[1].count", "example[0] offset_mm", "example[0] label"]
    assert [r[2] for r in rows] == [2, [0.0, 1.0], "three"]
    assert [r[4] for r in rows] == ["pass", "pass", "pass"] and data["failed"] == 0
    assert envelope("meta.validation", op="x.valtest.table")["verdict"] == "pass"


def test_planned_case_with_text_and_zero() -> None:
    """A reserved contract's case may expect text (a frame kind) and 0: the text row has no band (None, compared
    equal), 0.05 at relative 0.01 has the band 0.05 x 0.01 = 5e-4, and 0 keeps its relative tolerance as an absolute
    band (|actual| <= 0.01, as the contract kit compares cases); every row is planned, never E_INTERNAL."""
    data = call("meta.validation", op="x.valtest.planned").data
    rows = {r[0]: r for r in data["rows"]["rows"]}
    assert rows["case[0] frames[0].kind"][1:4] == ["flatness", None, None]
    assert rows["case[0] frames[0].value_mm"][3] == pytest.approx(5e-4)
    assert rows["case[0] gap_mm"][3] == pytest.approx(0.01)
    assert [r[4] for r in rows.values()] == ["planned"] * 3


def test_missing_tool_rows_are_skipped() -> None:
    """An example whose op needs a missing program cannot run here: its row is skipped (E_TOOL_MISSING), not
    failed; with nothing re-run there is no check and no verdict, and the summary counts the skipped row."""
    env = envelope("meta.validation", op="x.valtest.tooled")
    row = env["data"]["rows"]["rows"][0]
    assert row[2] == "E_TOOL_MISSING" and row[4] == "skipped"
    assert env["data"]["failed"] == 0
    assert "verdict" not in env and "checks" not in env
    assert env["summary"].endswith("examples 0/0 pass, 1 skipped (missing tool)")


def test_nothing_to_rerun_gives_no_verdict() -> None:
    """The test plugin example carries no expectation: no row is re-run, so meta.validation gives no check and no verdict
    (never "pass") and says so."""
    env = envelope("meta.validation", op="x.valtest.noassert")
    assert env["data"]["rows"]["rows"] == []
    assert "verdict" not in env and "checks" not in env
    assert "no example carries expectations" in env["summary"]


def test_installed_tool_failure_is_not_skipped():
    result = call("meta.validation", op="x.valtest.broken")
    assert result.verdict == "fail"
    assert result.data["failed"] == 1 and result.data["skipped"] == 0
    assert result.data["rows"]["rows"][0][2:] == ["E_TOOL_FAILED", 0, "error"]


@pytest.mark.parametrize("enabled", [True, False])
def test_bundled_script_validation_respects_caller_policy(enabled, ws, monkeypatch):
    monkeypatch.setenv("CADFORAI_ALLOW_SCRIPTS", "1" if enabled else "0")
    response = call("meta.validation", op="model.script")
    assert response.data["failed"] == 0 and not ws.names()
    if enabled:
        assert response.verdict == "pass"
        assert response.data["evaluated"] == 2
    else:
        assert response.verdict is None
        assert response.data["skipped"] == 2
        assert "scripts disabled" in response.summary
        assert all(row[2] == "E_SCRIPTS_DISABLED" for row in response.data["rows"]["rows"])


@pytest.mark.parametrize(
    "name,metrics",
    [
        ("slice.run", {"layers", "effective_flow_ratio", "fill_missing_layers", "fill_layers_total"}),
        ("slice.detect", {"slicers[0].name", "slicers[1].name"}),
    ],
)
def test_manual_slicer_examples_report_why_no_rows_ran(name, metrics):
    result = call("meta.validation", op=name)
    assert result.verdict is None
    assert result.data["evaluated"] == 0 and result.data["skipped"] == len(metrics)
    assert {row[0] for row in result.data["rows"]["rows"]} == {f"example[0] {key}" for key in metrics}
    assert result.data["failed"] == 0
    assert all(row[2] == "live_tools=false" and row[-1] == "skipped" for row in result.data["rows"]["rows"])


def test_examples_never_use_the_callers_workspace_as_a_fixture(ws, monkeypatch):
    from cad_for_ai.core.workspace import Workspace
    from cad_for_ai.lib.viewer import store
    from cad_for_ai.testing import fixture_model

    block, _ = fixture_model("cube", size_mm=13)
    ws.save(block, "block", op="test", result=None)
    ws.save(block, "post", op="test", result=None)
    store.update_notes(ws, "add", {"model": "block", "text": "Keep me", "ref": "cube.top"}, base_rev=0)
    store.write_selection(
        ws, {"model": "post", "items": [{"kind": "face", "ref": "cube.top", "at_mm": [0, 0, 13]}]}, base_rev=0
    )
    checks = ws.root / "checks.cadforai.json"
    checks.write_bytes(b"existing regression data")
    raster = ws.root / "drawing.png"
    raster.write_bytes(b"existing image data")
    kept = [checks, raster, ws.state / "names.json", ws.state / "viewer/selection.json", ws.state / "viewer/notes.json"]
    before = [p.read_bytes() for p in kept]
    collector = Workspace.gc
    roots = []

    def observe_gc(self, *args, **kwargs):
        assert self.root != ws.root
        roots.append(self.root)
        return collector(self, *args, **kwargs)

    monkeypatch.setattr(Workspace, "gc", observe_gc)
    for name in (
        "ws.gc",
        "ws.info",
        "ws.models",
        "model.history",
        "check.regress",
        "mesh.primitive",
        "viewer.notes",
        "viewer.selection",
        "sketch.from_image",
    ):
        outcome = call("meta.validation", op=name)
        assert outcome.verdict == "pass", (name, outcome.data["rows"])
        assert outcome.data["evaluated"] and not outcome.data["failed"] and not outcome.data["skipped"]
        assert before == [p.read_bytes() for p in kept]
    assert roots and all(not p.exists() for p in roots)


def test_result_dependent_examples_leave_project_cases_untouched(ws) -> None:
    checks = ws.root / "checks.cadforai.json"
    checks.write_bytes(b"existing project data")
    for op_name in ("report.diff", "report.regress"):
        checked = call("meta.validation", op=op_name)
        assert checked.verdict == "pass" and checked.data["failed"] == 0
        assert checked.data["rows"]["rows"]
        assert checks.read_bytes() == b"existing project data"


def test_unknown_op() -> None:
    """An unknown op name is E_OP_UNKNOWN with did_you_mean."""
    with pytest.raises(CadError) as info:
        call("meta.validation", op="meta.unit")
    assert info.value.code == "E_OP_UNKNOWN"
    assert "meta.units" in info.value.did_you_mean
