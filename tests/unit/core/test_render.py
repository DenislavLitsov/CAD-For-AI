"""Envelope rendering (sections 4.7 and 9, acceptance 8.1 "Envelope"): rounding by suffix and accuracy, key order and
omission, tables, the shrinking order, since and fields, trust-critical warnings at every level, meta rules, the text
format, the documented example envelopes byte for byte, and estimate_tokens as the only estimator."""

from __future__ import annotations

import ast
import json
import math
import re
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai import call
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.render import ENVELOPE_KEYS, dumps, estimate_tokens, render, render_text, round_value
from cad_for_ai.core.result import Check, Result, apply_status

SRC = Path(__file__).resolve().parents[3] / "src" / "cad_for_ai"


def test_rounding_by_suffix_and_accuracy() -> None:
    assert round_value("thickness_mm", 1.23456789) == 1.235  # step 0.001
    assert round_value("thickness_mm", 1.23456789, accuracy={"abs_mm": 0.1}) == 1.23  # 10^(floor(log10 0.1) - 1)
    assert round_value("thickness_mm", 1.23456789, accuracy={"thickness_mm": 0.1}) == 1.23
    assert round_value("volume_mm3", 18544.212345) == 18544.21
    assert round_value("x_mm", 12345.6789) == 12345.68  # at most 7 significant digits
    assert round_value("x_mm", 123456789.4) == 123456789  # that never cuts whole millimetres
    assert round_value("mass_kg", 1.234567) == 1.2346  # step 0.0001
    assert round_value("angle_deg", 44.00499) == 44.0
    assert round_value("factor", 0.123456) == 0.1235  # unsuffixed floats: 4 significant
    assert round_value("count", 17) == 17  # ints exact
    assert round_value("alpha_per_c", 6.8123456e-5) == 6.81235e-5  # 6 significant
    assert round_value("x_mm", -0.0) == 0
    assert round_value("x_mm", math.nan) is None
    assert round_value("x_mm", math.inf) is None
    assert round_value("at", [12.3456, -3.14159, 8.3]) == [12.35, -3.14, 8.3]  # `at` to 0.01
    assert round_value("com_mm", [-0.5081, 1e-17, 4.0], size_mm=72.0) == [-0.508, 0, 4]
    assert round_value("x_mm", 3e-8, size_mm=1e5) == 0  # |x| < 1e-9 x size
    assert round_value("inertia_g_mm2", [[7140.0712, 0.0], [0.0, 21955.0]]) == [[7140.07, 0], [0, 21955]]
    stats = round_value("thickness_mm", {"n": 4, "min": 1.00049, "max": 2.123456})
    assert stats == {"n": 4, "min": 1.0, "max": 2.123}  # nested keys inherit the unit
    assert round_value("mass_g", 50.0691234, accuracy={"rel": 1e-9}) == 50.069


def test_small_values_keep_four_digits() -> None:
    """The step of a unit (0.01 MPa, 0.001 mm, 0.1 mm/s) suits large values: below 1000 steps four digits count."""
    assert round_value("pressure_limit_mpa", 0.016) == 0.016
    assert round_value("pressure_margin_mpa", -0.0040000001) == -0.004
    assert round_value("pressure_limit_mpa", 0.00349876) == 0.003499
    assert round_value("ixx_mm4", 0.00675) == 0.00675
    assert round_value("strain_ratio", 3.6e-05) == 3.6e-05
    assert round_value("speed_mm_s", 0.0333333333) == 0.03333
    assert round_value("speed_mm_s", 0.052) == 0.052
    assert round_value("speed_mm_s", 52.35987755983) == 52.36
    assert round_value("time_s", 0.034567) == 0.03457
    assert round_value("wall_mm", 0.344123) == 0.3441
    assert round_value("wall_mm", 12.344123) == 12.344
    assert round_value("stress_mpa", 101.23456) == 101.23
    # the accuracy of the operation still ends the digits: +-0.01 mm carries no fourth digit here
    assert round_value("wall_mm", 0.344123, accuracy={"abs_mm": 0.01}) == 0.344
    assert round_value("wall_mm", 0.0344123, accuracy={"abs_mm": 0.01}) == 0.034


def test_whole_numbers_stay_whole() -> None:
    assert round_value("cycles", 24691.0) == 24691
    assert round_value("cycles", 123456.789) == 123457
    assert round_value("cycles", 1234.5) == 1234
    assert round_value("factor", 237.65) == 237.7
    assert round_value("volume_mm3", 123456789.0) == 123456789


def test_noise_around_zero_is_zero() -> None:
    """What doubles leave of zero, relative to the part, to the vector or to the sides of a check, is no result."""
    assert round_value("pressure_margin_mpa", 1.7e-18) == 0
    assert round_value("volume_removed_mm3", 3e-7, size_mm=17.3) == 0  # 1e-9 x 17.3^3 = 5e-6 mm3
    assert round_value("volume_removed_mm3", 0.004, size_mm=17.3) == 0.004
    assert round_value("volume_removed_mm3", 1000.0, size_mm=1e5) == 1000  # a pocket in a building
    assert round_value("tilt_deg", 8.5377e-07, size_mm=50.0) == 0  # acos(1 - 1e-16)
    assert round_value("residual_ratio", 4.334e-08, size_mm=50.0) == 0
    # a stress, a strain or the twist of a shaft is small without being noise, however large the part
    assert round_value("stress_mpa", 5.1234e-07, size_mm=1000.0) == 5.123e-07
    assert round_value("strain_ratio", 5e-07, size_mm=1000.0) == 5e-07
    assert round_value("twist_deg", 2.3e-06) == 2.3e-06
    assert round_value("com_mm", [1.234e-7, 0.03456, 12.5]) == [0, 0.035, 12.5]
    assert round_value("velocity_mm_s", [0.0, 2.1e-18, 0.03333333]) == [0, 0, 0.03333]
    assert round_value("axis", [6.123233995736766e-17, 0.0, 1.0]) == [0, 0, 1]
    assert round_value("inertia_g_mm2", [[7140.0712, 3.2e-7], [3.2e-7, 21955.0]]) == [[7140.07, 0], [0, 21955]]
    full = _full(
        checks=[{"id": "calc.max_stress_mpa", "status": "pass", "value": 0.3, "limit": 0.1 + 0.2, "unit": "mpa"}]
    )
    full["checks"][0]["margin"] = full["checks"][0]["limit"] - 0.3
    assert json.loads(render(full))["checks"]["rows"][0][2:] == [0.3, 0.3, 0]


def test_balanced_forces_leave_no_digits() -> None:
    """Two supports push against each other with 10 N. What the solver leaves of the sum, of its moment and of a third
    support is zero, and a load of a millionth of a newton in a reply of its own is not."""
    rows = [["left", [0, 0, 10.0]], ["right", [0, 2e-7, -10.0]], ["top", [-6.86e-7, 1e-6, 3.2e-6]]]
    data = {"reaction_force_n": [2.355e-6, 0, -1e-7], "reaction_moment_nmm": [3.18e-6, 0, 0], "arm_nmm": [0, 400.0, 0]}
    data |= {"fixture_reactions": {"cols": ["at", "force_n"], "rows": rows}, "stress_mpa": 2.1e-6}
    shown = json.loads(render(_full(data=data)))["data"]
    assert shown["reaction_force_n"] == [0, 0, 0] and shown["reaction_moment_nmm"] == [0, 0, 0]
    assert [row[1] for row in shown["fixture_reactions"]["rows"]] == [[0, 0, 10], [0, 0, -10], [0, 0, 0]]
    assert shown["stress_mpa"] == 2.1e-06
    assert json.loads(render(_full(data={"applied_force_n": [0, 0, 1e-6]})))["data"]["applied_force_n"] == [0, 0, 1e-06]


def test_independent_values_of_a_list_are_rounded_one_by_one() -> None:
    """Gaps of 0.4 um and 12.5 mm are two results; the components of a position are one."""
    data = {"gaps_mm": [0.000412345, 12.5], "at_mm": [0.000412345, 12.5, 0]}
    metrics = {"gaps_mm": {"unit": "mm", "shape": "list"}, "at_mm": {"unit": "mm", "shape": "vec3"}}
    shown = json.loads(render(_full(data=data, metrics=metrics)))["data"]
    assert shown == {"gaps_mm": [0.0004123, 12.5], "at_mm": [0, 12.5, 0]}


def test_values_to_calculate_with_keep_their_digits() -> None:
    """A metric declared exact and everything called pose: relative error below 1e-9, whatever a name ends in."""
    third = 1000 / 3
    pose = {"slide_mm": -1198.4765915529238, "lid_s": 112.38, "rod": 1.4e-15, "crank": 175.0}
    rows = [["n1", pose], ["n2", {"hinge": third}]]
    data = {
        "value": third,
        "small": 1.23456789012e-7,
        "plate_transform": [[0.70710678118654757, 6.1e-17], [123.4567891234, 1]],
    }
    data |= {"pose": pose, "notes": {"cols": ["id", "pose"], "rows": rows}, "view": {"pose": pose, "zoom": 2.123456}}
    metrics = {k: {"unit": "factor", "exact": True} for k in ("value", "small")}
    for detail in ("normal", "full"):
        shown = json.loads(render(_full(data=data, metrics=metrics), detail=detail))["data"]
        assert shown["value"] == 333.333333333 and shown["small"] == 1.23456789012e-7
        assert shown["plate_transform"] == [[0.707106781, 0], [123.456789123, 1]]
        for found in (shown["pose"], shown["notes"]["rows"][0][1], shown["view"]["pose"]):
            assert found == {"slide_mm": -1198.476591552924, "lid_s": 112.38, "rod": 0, "crank": 175}
        assert abs(shown["notes"]["rows"][1][1]["hinge"] - third) < 1e-9
        assert shown["view"]["zoom"] == 2.123


def _full(**extra: Any) -> dict[str, Any]:
    full: dict[str, Any] = {
        "meta": {"v": 1, "ms": 12},
        "data": {},
        "id": "r:91ab03c4",
        "op": "calc.demo@1.0.0",
        "ok": True,
        "summary": "demo",
        "checks": [],
        "findings": [],
        "models": {},
        "files": {},
        "warn": [],
        "metrics": {},
    }
    full.update(extra)
    return full


def test_exact_result_keeps_nested_tables_checks_and_locations_without_private_fields() -> None:
    from cad_for_ai.core.render import stored_envelope

    number = 1.23456789123456
    rows = [{"height_mm": number + i} for i in range(3)]
    raw = _full(
        data={"items": rows, "tiny_mm": 1.2e-15},
        size_mm=100,
        key="internal",
        params={"source": "not for display"},
        checks=[
            {"id": "test.height_mm", "unit": "mm", "status": "pass", "value": number, "limit": 2, "margin": 2 - number}
        ],
        findings=[{"code": "EXAMPLE", "at": [0, 0, number], "unit": "mm", "value": number, "internal": "private"}],
    )
    usual = json.loads(render(raw, detail="full"))
    assert usual["data"]["tiny_mm"] == 0
    full = stored_envelope(raw)
    assert full["data"]["tiny_mm"] == 1.2e-15
    assert full["data"]["items"] == {"cols": ["height_mm"], "rows": [[number + i] for i in range(3)]}
    assert full["checks"]["rows"][0][2:] == [number, 2, 2 - number]
    assert full["findings"]["top"] == [{"code": "EXAMPLE", "at": [0, 0, number], "unit": "mm", "value": number}]
    assert not full.keys() & {"key", "metrics", "size_mm", "params"}


def test_replayable_motion_poses_are_safe_even_with_unit_like_joint_names() -> None:
    pose = {"small_mm": 1.2e-11, "turn_deg": 1.234567898765}
    raw = _full(
        op="asm.sweep@1.2.0",
        size_mm=500,
        data={
            "at_pose": pose,
            "first_contact_pose": pose,
            "first_overlap_pose": pose,
            "first_overlap_mm3": 3.9e-15,
            "review_interval": {"from_pose": pose, "to_pose": pose},
        },
    )
    assert json.loads(render(raw))["data"] == raw["data"]


def test_key_order_and_omission_of_empty_keys() -> None:
    text = render(_full(data={"b_mm": 2.0, "a_mm": 1.0}, method="analytic", accuracy={"abs_mm": 0.01}))
    env = json.loads(text)
    assert list(env) == ["ok", "op", "id", "summary", "data", "method", "accuracy", "meta"]
    assert [k for k in ENVELOPE_KEYS if k in env] == list(env)
    assert list(env["data"]) == ["b_mm", "a_mm"]  # the op's metric order is kept
    assert env["meta"] == {"v": 1}
    assert text.isascii()
    assert " " not in text.replace("calc.demo", "")  # compact separators


def test_tables_for_three_or_more_homogeneous_records() -> None:
    rows3 = [{"at": [0, 0, 1], "size": 1.0}, {"at": [1, 0, 1], "size": 2.0}, {"at": [2, 0, 1], "size": 3.0}]
    env = json.loads(render(_full(data={"spots": rows3, "two": rows3[:2], "mixed": [*rows3[:2], {"x": 1}]})))
    assert env["data"]["spots"] == {"cols": ["at", "size"], "rows": [[[0, 0, 1], 1], [[1, 0, 1], 2], [[2, 0, 1], 3]]}
    assert env["data"]["two"] == [{"at": [0, 0, 1], "size": 1}, {"at": [1, 0, 1], "size": 2}]
    assert isinstance(env["data"]["mixed"], list)


def _big() -> dict[str, Any]:
    findings = [
        {"code": "FDM_ISLAND", "sev": "fail", "at": [float(i), 0.0, 1.0], "size": 5.0 - i, "hint": "x" * 30}
        for i in range(6)
    ]
    data = {"keep_mm": 1.0, "series_mm": [float(i) for i in range(50)], "b_mm": 2.0, "c_mm": 3.0, "d_mm": 4.0}
    metrics = {
        "keep_mm": {"unit": "mm", "priority": 0},
        "series_mm": {"unit": "mm", "priority": 1, "shape": "list"},
        "b_mm": {"unit": "mm", "priority": 1},
        "c_mm": {"unit": "mm", "priority": 1},
        "d_mm": {"unit": "mm", "priority": 2},
    }
    warn = [{"code": "W_UNITS_ASSUMED", "msg": "units assumed"}, {"code": "W_SLIVERS_REMOVED", "msg": "slivers"}]
    warn += [{"code": "W_NAMES_RESET", "msg": f"names reset {i}"} for i in range(5)]
    return _full(
        data=data, metrics=metrics, findings=findings, warn=warn, verdict="fail", meta={"v": 1, "cached": True}
    )


def test_priority_two_metrics_only_at_full_detail() -> None:
    normal = json.loads(render(_big(), budget_tokens=100000))
    full = json.loads(render(_big(), detail="full"))
    assert "d_mm" not in normal["data"]
    assert normal["more"] == ["data.d_mm"]
    assert full["data"]["d_mm"] == 4
    assert len(normal["findings"]["top"]) == 5
    assert len(full["findings"]["top"]) == 6
    assert len(normal["warn"]) == 5  # <= 5 at normal, critical codes kept
    assert {w["code"] for w in normal["warn"]} >= {"W_UNITS_ASSUMED", "W_SLIVERS_REMOVED"}
    assert len(full["warn"]) == 7


def test_shrinking_order() -> None:
    """findings 5 -> 3 -> 1, then lists over 12 -> stats, then priority 1 metrics -> more, then non-critical warnings
    beyond 3; ok, op, id, summary, verdict, critical warning codes and meta.cached are never dropped."""
    full = _big()

    def shrink(budget: int) -> dict[str, Any]:
        return json.loads(render(full, budget_tokens=budget))

    def size(env: dict[str, Any]) -> int:
        return estimate_tokens(dumps(env))

    start = shrink(100000)
    env = shrink(size(start) - 1)
    assert len(env["findings"]["top"]) == 3 and isinstance(env["data"]["series_mm"], list)
    env = shrink(size(env) - 1)
    assert len(env["findings"]["top"]) == 1 and isinstance(env["data"]["series_mm"], list)
    env = shrink(size(env) - 1)
    assert env["data"]["series_mm"] == {"n": 50, "min": 0, "p05": 2.45, "p50": 24.5, "p95": 46.55, "max": 49}
    assert env["truncated"] == {"data.series_mm": [0, 50]}
    assert "b_mm" in env["data"]
    env = shrink(size(env) - 1)
    assert "c_mm" not in env["data"] and "data.c_mm" in env["more"]
    assert env["data"]["keep_mm"] == 1
    env = shrink(10)
    assert set(env["data"]) == {"keep_mm"}  # priority 0 is never moved
    codes = [w["code"] for w in env["warn"]]
    assert len(codes) == 3 and {"W_UNITS_ASSUMED", "W_SLIVERS_REMOVED"} <= set(codes)
    for key in ("ok", "op", "id", "summary", "verdict"):
        assert key in env
    assert env["meta"]["cached"] is True


def test_a_small_budget_never_lists_every_moved_metric() -> None:
    """30 priority-1 metrics at a 40-token budget: all of them move out of data, and `more` names the whole block
    once ("data") instead of 30 paths, so the shrunk envelope is shorter than the default one and fits."""
    data = {f"m{i:02d}_mm": i + 0.5 for i in range(30)}
    full = _full(data=data, metrics={key: {"unit": "mm", "priority": 1} for key in data})
    default = render(full)
    small = render(full, budget_tokens=40)
    env = json.loads(small)
    assert "data" not in env and env["more"] == ["data"]
    assert len(small) < len(default)
    assert estimate_tokens(small) <= 40


def test_detail_summary() -> None:
    full = _big()
    full["checks"] = [
        vars(apply_status(Check("fdm.islands", 2, 0))),
        vars(apply_status(Check("fdm.overhang_mm2", 1.0, 5.0, unit="mm2"))),
    ]
    env = json.loads(render(full, detail="summary", budget_tokens=1000))
    assert list(env) == ["ok", "op", "id", "summary", "verdict", "checks", "warn", "meta"]
    assert env["checks"]["rows"] == [["fdm.islands", "fail", 2, 0, -2]]  # failing rows only
    assert env["warn"] == ["W_UNITS_ASSUMED", "W_SLIVERS_REMOVED"]  # trust-critical codes only
    assert env["meta"] == {"cached": True}
    text = render(full, detail="summary")  # default summary budget: 60 tokens
    assert estimate_tokens(text) <= 60
    env = json.loads(text)
    assert "checks" not in env  # failing rows go first; the never-dropped keys stay
    assert env["warn"] == ["W_UNITS_ASSUMED", "W_SLIVERS_REMOVED"]
    assert env["meta"] == {"cached": True}


def test_since_gives_changed_or_unchanged() -> None:
    old = _full(data={"islands": 2, "overhang_mm2": 18.2}, verdict="fail")
    old["checks"] = [vars(apply_status(Check("fdm.islands", 2, 0)))]
    new = _full(data={"islands": 0, "overhang_mm2": 18.2000001}, verdict="pass", id="r:4f2e19a0")
    new["checks"] = [vars(apply_status(Check("fdm.islands", 0, 0)))]
    env = json.loads(render(new, since=old))
    assert "data" not in env and "checks" not in env
    assert env["changed"] == {
        "data.islands": [2, 0],
        "verdict": ["fail", "pass"],
        "checks.fdm.islands": ["fail", "pass"],
    }
    assert json.loads(render(old, since=old))["changed"] == {"unchanged": True}


def test_fields_projection_keeps_trust_critical_codes() -> None:
    full = _big()
    env = json.loads(render(full, fields=["data.b_mm", "d_mm", "verdict"]))
    assert env == {
        "ok": True,
        "op": "calc.demo@1.0.0",
        "id": "r:91ab03c4",
        "verdict": "fail",
        "data": {"b_mm": 2, "d_mm": 4},
        "warn": ["W_UNITS_ASSUMED", "W_SLIVERS_REMOVED"],
        "meta": {"cached": True},
    }


def test_select_vector_and_named_table_cells_in_display_units() -> None:
    rows = [[10, [2, 4, 8.00612]], [11, [-1, -3, -5]]]
    table = {"cols": ["i", "force_n"], "rows": rows}
    full = _full(data={"com_mm": [0.23, -2, 3.45678], "applied": table, "faces": {"2": "edge"}})
    fields = ["com_mm.2", "data.applied.rows.0.force_n.2", "applied.rows.1.1.0", "faces.2"]
    result = json.loads(render(full, fields=fields))
    assert result["data"] == {
        "com_mm": {"2": 3.457},
        "applied": {"rows": {"0": {"force_n": {"2": 8.006}}, "1": {"1": {"0": -1}}}},
        "faces": {"2": "edge"},
    }
    assert rows[0][1][2] == 8.00612


@pytest.mark.parametrize("parent", ["data", "data.t", "data.t.rows", "data.t.rows.0", "data.t.rows.0.point_mm"])
def test_whole_requested_parent_wins_in_either_order(parent) -> None:
    cell = "data.t.rows.0.point_mm.1"
    full = _full(data={"t": {"cols": ["point_mm"], "rows": [[[9, 8, 7]], [[3, 2, 1]]]}, "other": 2})
    for fields in ([cell, parent], [parent, cell], [parent, parent, cell]):
        assert render(full, fields=fields) == render(full, fields=[parent])


def test_invalid_and_ambiguous_occurrences_never_return_a_neighbour() -> None:
    full = _full(
        data={"a": [1.32], "t": {"cols": ["id", "id"], "rows": [[101, 102]]}, "attr": "abc"},
        key="internal",
        params={"password": "unavailable"},
    )
    fields = ["a.-1", "a.1", "a.²", "a." + "0" * 8000, "attr.0", "t.rows.0.id", "key", "params.password"]
    result = json.loads(render(full, fields=fields))
    assert set(result) == {"ok", "op", "id"}
    assert json.loads(render(full, fields=["t.rows.0.1"]))["data"]["t"]["rows"]["0"]["1"] == 102


def test_meta_rules() -> None:
    full = _full(meta={"v": 1, "ms": 31, "cached": True, "converted": ["t_mm: 1 in -> 25.4"]})
    for detail in ("summary", "normal", "full"):
        assert json.loads(render(full, detail=detail))["meta"]["cached"] is True
    assert "ms" not in json.loads(render(full))["meta"]
    assert json.loads(render(full, detail="full"))["meta"] == {
        "cached": True,
        "v": 1,
        "converted": ["t_mm: 1 in -> 25.4"],
        "ms": 31,
    }
    assert json.loads(render(_full(meta={"v": 1, "cached": False})))["meta"] == {"v": 1}


def test_trust_critical_marker_ends_the_generated_summary(tmp_path: Path) -> None:
    with use_registry(Registry(packages=(), plugins=False, cache_dir=tmp_path)):

        @op("measure.fakeunits", version="1.0.0", returns={"mass_g": Metric("g", "mass", priority=0)})
        def fake(ctx: Ctx) -> dict:
            """Mass of a unitless file.

            Args:
            """
            ctx.warn("W_UNITS_ASSUMED", "STL read as mm")
            ctx.warn("W_NAMES_RESET", "names reset")
            return {"mass_g": 12.4}

        env = call("measure.fakeunits")
        assert env.summary == "mass_g 12.4 (units assumed)"
        assert json.loads(env.to_json("summary"))["warn"] == ["W_UNITS_ASSUMED"]
        assert json.loads(render(env.full, fields=["mass_g"]))["warn"] == ["W_UNITS_ASSUMED"]
        assert {w["code"] for w in json.loads(env.to_json("normal", budget_tokens=1))["warn"]} >= {"W_UNITS_ASSUMED"}


def test_a_long_summary_ends_after_a_whole_word(tmp_path: Path) -> None:
    """A summary holds 160 characters, with the marker of a critical warning. What does not fit goes word by word: cut
    anywhere, "needs 12.75 mm" could end as "needs 1"."""
    with use_registry(Registry(packages=(), plugins=False, cache_dir=tmp_path)):

        @op("measure.fakelong", version="1.0.0", returns={"mass_g": Metric("g", "mass", priority=0)})
        def fake(ctx: Ctx, words: int = 1, warn: bool = False) -> Result:
            """A result with a long summary.

            Args:
                words: how many.
                warn: with a critical warning.
            """
            if warn:
                ctx.warn("W_UNITS_ASSUMED", "STL read as mm")
            return Result(data={"mass_g": 1.0}, summary=" ".join(["needs 12.75 mm"] * words))

        for warn, tail in ((False, ""), (True, " (units assumed)")):
            assert call("measure.fakelong", words=3, warn=warn).summary == " ".join(["needs 12.75 mm"] * 3) + tail
            for words in range(9, 14):
                text = call("measure.fakelong", words=words, warn=warn).summary
                whole = " ".join(["needs 12.75 mm"] * words)
                if len(whole + tail) <= 160:
                    assert text == whole + tail
                    continue
                kept = text.removesuffix(tail).removesuffix(" ...")
                assert 145 <= len(text) <= 160 and text.endswith(" ..." + tail)
                assert whole.startswith(kept + " ") and set(kept.split()) == {"needs", "12.75", "mm"}


def test_operations_leave_the_shortening_to_the_runtime() -> None:
    """The runtime ends a long summary after a whole word. An operation that cuts its own at 160 characters before
    gives half a number: "ray, 200" for 20000 samples."""
    cut = re.compile(r"\[\s*:\s*(?:1[56]\d|SUMMARY_MAX_CHARS)\s*\]")
    files = [p for folder in ("ops", "lib/printcheck", "lib/std") for p in (SRC / folder).rglob("*.py")]
    assert len(files) > 100 and [p.name for p in files if cut.search(p.read_text(encoding="utf-8"))] == []


def test_text_format() -> None:
    full = _full(op="check.fdm@1.0.0", summary="FAIL 2 islands", verdict="fail", data={"islands": 2})
    full["checks"] = [vars(apply_status(Check("fdm.islands", 2, 0)))]
    full["findings"] = [{"code": "FDM_ISLAND", "sev": "fail", "at": [12.4, -3.1, 8.3], "ref": "lid.latch"}]
    full["warn"] = [{"code": "W_UNITS_ASSUMED", "msg": "units assumed"}]
    assert render_text(full).splitlines() == [
        "FAIL check.fdm r:91ab03c4 | FAIL 2 islands",
        "islands 2",
        "check fdm.islands fail 2 0",
        "finding FDM_ISLAND fail at 12.4,-3.1,8.3 ref lid.latch",
        "warn W_UNITS_ASSUMED",
    ]


def test_documented_error_envelope_is_reproduced_byte_for_byte() -> None:
    """The first error example of section 4.8 (70 tokens there)."""
    expected = (
        '{"ok":false,"op":"check.fdm@1.0.0","id":"r:0c1f9e22","error":{"code":"E_PARAM_UNKNOWN","msg":"unknown '
        'param \'min_wall\'","fix":"rename to min_wall_mm","param":"min_wall","retry":{"min_wall_mm":0.8},'
        '"did_you_mean":["min_wall_mm"]},"meta":{"v":1}}'
    )
    full = {
        "meta": {"v": 1},
        "error": {
            "did_you_mean": ["min_wall_mm"],
            "msg": "unknown param 'min_wall'",
            "code": "E_PARAM_UNKNOWN",
            "fix": "rename to min_wall_mm",
            "param": "min_wall",
            "retry": {"min_wall_mm": 0.8},
        },
        "id": "r:0c1f9e22",
        "op": "check.fdm@1.0.0",
        "ok": False,
    }
    assert render(full) == expected
    assert estimate_tokens(expected) == 70


def _error_tokens(text: str) -> int:
    env = json.loads(text)
    env.get("error", {}).pop("candidates", None)  # candidate rows are not counted (4.8)
    return estimate_tokens(dumps(env))


def test_error_envelopes_stay_within_120_tokens() -> None:
    """Regression (review F13): section 9 caps error envelopes at 120 tokens (candidate rows excluded). A many-problem
    validation error keeps its first problems, code, retry and did_you_mean and counts the rest; a long `allowed`
    list is cut with a note; candidate rows stay."""
    names = [f"param_{i}_mm" for i in range(40)]
    problems = [f"param_{i}_mm: must be > 0, got -{i}" for i in range(12)]
    full = {
        "ok": False,
        "op": "check.fakemany@1.0.0",
        "id": "r:0123abcd",
        "warn": [{"code": "W_PLUGIN_SHADOWED", "msg": "x.fake.op from dist:fake==1 shadows the built-in op"}],
        "error": {
            "code": "E_PARAM_RANGE",
            "msg": "; ".join(problems),
            "fix": "fix every listed parameter of check.fakemany (" + ", ".join(names[:12]) + ")",
            "retry": {"param_0_mm": 1},
            "did_you_mean": ["param_0_mm"],
            "allowed": [{name: [0, None]} for name in names[:12]],
            "candidates": [{"ref": f"face{i}", "area_mm2": i} for i in range(5)],
        },
        "meta": {"v": 1},
    }
    for detail in ("normal", "summary"):
        text = render(full, detail=detail)
        assert _error_tokens(text) <= 120, (detail, text)
        error = json.loads(text)["error"]
        assert error["code"] == "E_PARAM_RANGE"
        assert error["retry"] == {"param_0_mm": 1} and error["did_you_mean"] == ["param_0_mm"]
        assert error["msg"].startswith(problems[0]) and "more" in error["msg"]
        assert len(error["candidates"]["rows"]) == 5
    assert _error_tokens(render(full, fields=["data.x"])) <= 120
    assert json.loads(render(full, detail="full"))["error"]["msg"] == "; ".join(problems)  # full keeps everything
    unknown = {
        "ok": False,
        "op": "check.fakemany@1.0.0",
        "id": "r:0123abcd",
        "error": {
            "code": "E_PARAM_UNKNOWN",
            "msg": "unknown param 'supports'",
            "fix": "use the parameter names of check.fakemany",
            "param": "supports",
            "allowed": names,
        },
        "meta": {"v": 1},
    }
    text = render(unknown)
    assert _error_tokens(text) <= 120
    error = json.loads(text)["error"]
    assert error["param"] == "supports" and error["allowed"] == names[: len(error["allowed"])]
    assert f"{len(names) - len(error['allowed'])} more allowed values" in error["msg"]


def test_what_is_said_about_the_folder_does_not_shorten_an_error() -> None:
    """A long path of the project or of a second file of the same name comes on top of the 120 tokens: the message
    and the fix stay whole. Another warning still gives way to them."""
    path = "D:/projects/customer/2026/gearbox/housing/variants/wide/part.stl"
    error = {
        "code": "E_MODEL_LOAD",
        "msg": "part.stl holds no triangles",
        "fix": "check that the file is complete and of the format its extension says (or pass format=)",
    }
    full = {
        "ok": False,
        "op": "io.read@1.0.0",
        "id": "r:0123abcd",
        "warn": [
            {"code": "W_FILE_SHADOWED", "msg": f"read the project's part.stl; another one is {path} " * 3},
            {"code": "W_FOLDER_RESTRICTED", "msg": "settings were ignored " * 8},
            {"code": "W_PLUGIN_SHADOWED", "msg": "x.fake.op from dist:fake==1 shadows the built-in op " * 5},
        ],
        "error": error,
        "meta": {"v": 1, "workspace": path},
    }
    shown = json.loads(render(full))
    assert shown["error"] == error and shown["meta"]["workspace"] == path
    assert [w["code"] for w in shown["warn"]] == ["W_FILE_SHADOWED", "W_FOLDER_RESTRICTED"]


def test_documented_mass_envelope_is_reproduced_byte_for_byte() -> None:
    """The measure.mass example of section 9 (137 tokens there), from full-precision values."""
    expected = (
        '{"ok":true,"op":"measure.mass@1.0.0","id":"r:5be0c1d2","summary":"mass 50.069 g (al6061 2.7 g/cm3), '
        'volume 18544.21 mm3, CoM (-0.508, 0, 4) mm","data":{"mass_g":50.069,"volume_mm3":18544.21,'
        '"density_g_cm3":2.7,"com_mm":[-0.508,0,4],"inertia_com_g_mm2":[[7140.07,0,0],[0,15349.01,0],[0,0,21955]],'
        '"principal_g_mm2":[7140.07,15349.01,21955],"principal_axes":[[1,0,0],[0,1,0],[0,0,1]],'
        '"gyration_mm":[11.942,17.509,20.94]},"method":"exact_brep","accuracy":{"rel":1e-9},"meta":{"v":1}}'
    )
    full = _full(
        op="measure.mass@1.0.0",
        id="r:5be0c1d2",
        summary="mass 50.069 g (al6061 2.7 g/cm3), volume 18544.21 mm3, CoM (-0.508, 0, 4) mm",
        data={
            "mass_g": 50.06937,
            "volume_mm3": 18544.2124,
            "density_g_cm3": 2.7,
            "com_mm": [-0.5082, -2.1e-15, 4.0000000001],
            "inertia_com_g_mm2": [[7140.0712, 0.0, -0.0], [0.0, 15349.0098, 0.0], [0.0, 0.0, 21955.001]],
            "principal_g_mm2": [7140.0712, 15349.0098, 21955.001],
            "principal_axes": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            "gyration_mm": [11.94182, 17.50893, 20.94011],
        },
        method="exact_brep",
        accuracy={"rel": 1e-9},
        meta={"v": 1, "ms": 40},
        size_mm=72.553,
    )
    assert render(full) == expected
    assert estimate_tokens(expected) == 137


def test_documented_check_envelope_is_reproduced_byte_for_byte() -> None:
    """The check.fdm example of section 9 (331 tokens there): checks table, findings, fix and accuracy. The example
    lists two findings' keys in another order than the normative Finding key order of 4.7 (code sev at extent count
    size value limit unit z_mm ref hint fix); the expected bytes follow 4.7, with the same characters and tokens."""
    expected = EXPECTED_FDM
    checks = [
        Check("fdm.islands", 2, 0),
        Check("fdm.z_gap_min_layers", 1, 2, ">="),
        Check("fdm.bridge_max_span_mm", 7.4, 6, unit="mm", sev="warn"),
        Check("fdm.thin_under_1line_mm2", 0, 0, unit="mm2"),
    ]
    accuracy = {"abs_mm": 0.001, "abs_deg": 0.3}
    full = _full(
        op="check.fdm@1.0.0",
        summary="FAIL 2 islands (worst 1.92 mm2 at lid.latch); z gap 1 layer at hinge1; overhang 18.2 mm2",
        verdict="fail",
        data={
            "layers": 214,
            "bodies": 2,
            "bodies_off_bed": 0,
            "fits_bed": True,
            "islands": 2,
            "overhang_mm2": 18.2,
            "thin_under_1line_mm2": 0,
            "thin_under_2lines_mm2": 3.1,
            "sparse_core_area_mm2": 0,
            "bridge_max_span_mm": 7.4,
            "z_gap_min_layers": 1,
            "xy_gap_min_mm": 0.41,
        },
        checks=[vars(apply_status(c, accuracy)) for c in checks],
        findings=[
            {"code": "FDM_ISLAND", "sev": "fail", "at": [12.4, -3.1, 8.3], "z_mm": [8.2, 8.4], "size": 1.92,
             "ref": "lid.latch", "hint": "chamfer the latch underside at 45 deg"},
            {"code": "FDM_ISLAND", "sev": "fail", "at": [16.0, 5.0, 12.0], "size": 0.31},
            {"code": "FDM_Z_GAP", "sev": "fail", "value": 1, "limit": 2, "at": [0.0, 31.5, 6.1],
             "ref": "hinge1.knuckle_gap", "hint": "raise the gap to 0.4 mm (2 layers)",
             "fix": {"op": "print.pip_hinge", "with": {"fit_face_mm": 0.4}}},
        ],
        method="exact_mesh",
        accuracy=accuracy,
        meta={"v": 1},
    )  # fmt: skip
    assert render(full) == expected
    assert estimate_tokens(expected) == 331


EXPECTED_FDM = (
    '{"ok":true,"op":"check.fdm@1.0.0","id":"r:91ab03c4","summary":"FAIL 2 islands (worst 1.92 mm2 at lid'
    '.latch); z gap 1 layer at hinge1; overhang 18.2 mm2","verdict":"fail","data":{"layers":214,"bodies":'
    '2,"bodies_off_bed":0,"fits_bed":true,"islands":2,"overhang_mm2":18.2,"thin_under_1line_mm2":0,"thin_'
    'under_2lines_mm2":3.1,"sparse_core_area_mm2":0,"bridge_max_span_mm":7.4,"z_gap_min_layers":1,"xy_gap'
    '_min_mm":0.41},"checks":{"cols":["id","status","value","limit","margin"],"rows":[["fdm.islands","fai'
    'l",2,0,-2],["fdm.z_gap_min_layers","fail",1,2,-1],["fdm.bridge_max_span_mm","warn",7.4,6,-1.4],["fdm'
    '.thin_under_1line_mm2","pass",0,0,0]]},"findings":{"n":3,"top":[{"code":"FDM_ISLAND","sev":"fail","a'
    't":[12.4,-3.1,8.3],"size":1.92,"z_mm":[8.2,8.4],"ref":"lid.latch","hint":"chamfer the latch undersid'
    'e at 45 deg"},{"code":"FDM_ISLAND","sev":"fail","at":[16,5,12],"size":0.31},{"code":"FDM_Z_GAP","sev'
    '":"fail","at":[0,31.5,6.1],"value":1,"limit":2,"ref":"hinge1.knuckle_gap","hint":"raise the gap to 0'
    '.4 mm (2 layers)","fix":{"op":"print.pip_hinge","with":{"fit_face_mm":0.4}}}]},"method":"exact_mesh"'
    ',"accuracy":{"abs_mm":0.001,"abs_deg":0.3},"meta":{"v":1}}'
)


def test_estimate_tokens() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcdefg") == 2  # 7 / 3.5
    assert estimate_tokens("abcdefgh") == 3  # ceil(8 / 3.5)
    assert estimate_tokens(chr(0xE9)) == 1  # 2 UTF-8 bytes


def test_estimate_tokens_is_the_only_estimator() -> None:
    """No other module of the package defines a token estimator, and the renderer's budget check uses it."""
    offenders = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_bytes())
        for node in ast.walk(tree):
            name = node.name.lower() if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else ""
            if "token" in name and any(word in name for word in ("estimate", "count", "budget", "len")):
                rel = path.relative_to(SRC).as_posix()
                if not (rel == "core/render.py" and node.name == "estimate_tokens"):
                    offenders.append(f"{rel}:{node.name}")
    assert offenders == []
    render_src = (SRC / "core" / "render.py").read_text(encoding="utf-8")
    fits = render_src.split("def _fits(")[1].split("\ndef ")[0]
    assert "estimate_tokens(" in fits
    assert "3.5" not in render_src.replace("/ 3.5)", "")  # the divisor appears once, in estimate_tokens


def test_rerun_is_byte_identical_excluding_meta() -> None:
    a = _full(data={"x_mm": 1.0}, meta={"v": 1, "ms": 5})
    b = _full(data={"x_mm": 1.0}, meta={"v": 1, "ms": 9})
    assert render(a) == render(b)
    assert render(a, detail="full") != render(b, detail="full")


@pytest.mark.parametrize("value", [0.1 + 0.2, 1e-9, 1e21, -7.0, 2.5e-5])
def test_floats_serialise_without_noise(value: float) -> None:
    text = dumps({"v": value})
    assert "e-0" not in text and "e+" not in text
    assert json.loads(text)["v"] == pytest.approx(value)
