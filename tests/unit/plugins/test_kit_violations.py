"""The contract kit catches every violation class of section 8.17 with a known-bad plugin file, and passes the
repaired file (negative controls): missing unit suffix, reserved parameter name, module-level heavy import (also in
a CLI command module), output on file descriptor 1, raw exception on bad input, nondeterminism, oversized
envelope, undeclared metric, unregistered code, an @interface without a case and an undeclared cross-package
ctx.call."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from cad_for_ai.plugins.contract import KitReport, check_calls, check_import, run_kit
from cad_for_ai.testing.contract import plugin_sandbox

HEADER = """\
from __future__ import annotations

import os
import random

from cad_for_ai.plugin import (
    CadError, Case, Ctx, Finding, Metric, Point2, PosLength, Result, interface, op, register_error,
)
"""


def _plugin(tmp_path: Path, stem: str, body: str) -> Path:
    path = tmp_path / f"{stem}.py"
    path.write_text(HEADER + "\n" + textwrap.dedent(body), encoding="utf-8")
    return path


def _kit(path: Path, *areas: str) -> KitReport:
    return run_kit(path, areas=areas or None, max_examples=5, workspace=path.parent / "kitws")


def _checks(report: KitReport) -> set[tuple[str, str]]:
    return {(p.area, p.check) for p in report.failures}


@pytest.fixture
def sandbox(tmp_path: Path):
    with plugin_sandbox(tmp_path) as reg:
        yield reg


def _op(
    stem: str,
    signature: str,
    body: str,
    *,
    returns: str = '{"v_mm": Metric("mm", "a length")}',
    examples: str = '[{"params": {}}]',
    extra: str = "",
    doc_args: str = "",
) -> str:
    """Source of one op x.<stem>.op with the given signature, body and decorator arguments."""
    args = textwrap.indent(doc_args.strip(), " " * 8) if doc_args.strip() else ""
    section = f"\n    Args:\n{args}\n" if args else ""
    return (
        f'@op("x.{stem}.op", version="0.1.0", returns={returns}, examples={examples}{extra})\n'
        f"def run_op({signature}):\n"
        f'    """A kit test op.\n{section}    """\n' + textwrap.indent(textwrap.dedent(body).strip(), "    ") + "\n"
    )


def test_good_plugin_passes_every_area(tmp_path: Path, sandbox: object) -> None:
    """The negative-control baseline: a correct op (open-belt length) passes spec, import, schema, run, errors,
    geometry, calls and accept."""
    path = _plugin(
        tmp_path,
        "goodbelt",
        """
        import math


        @op("x.goodbelt.length", version="0.1.0", cost="instant",
            returns={"length_mm": Metric("mm", "pitch length"), "wrap_small_deg": Metric("deg", "wrap angle")},
            examples=[{"params": {"d_small_mm": 20, "d_large_mm": 40, "center_mm": 100},
                       "expect": {"length_mm": (295.2486, 1e-3), "wrap_small_deg": (168.5217, 1e-3)}}])
        def belt(d_small_mm: PosLength, d_large_mm: PosLength, center_mm: PosLength) -> dict:
            \"\"\"Open-belt pitch length from two pulley diameters and their centre distance.

            Args:
                d_small_mm: smaller pulley diameter.
                d_large_mm: larger pulley diameter.
                center_mm: centre distance.
            \"\"\"
            if center_mm <= abs(d_large_mm - d_small_mm) / 2:
                raise CadError("E_PARAM_RANGE", "pulleys overlap", "make center_mm larger", param="center_mm")
            phi = math.asin((d_large_mm - d_small_mm) / (2 * center_mm))
            length = 2 * center_mm * math.cos(phi) + math.pi * (d_large_mm + d_small_mm) / 2
            return {"length_mm": length + phi * (d_large_mm - d_small_mm), "wrap_small_deg": 180 - 2 * math.degrees(phi)}
        """,
    )
    report = _kit(path)
    assert report.ok, [p.line() for p in report.failures]
    assert report.ops == ["x.goodbelt.length"]
    assert {"spec", "import", "schema", "run", "errors"} <= set(report.checks)


def test_missing_unit_suffix(tmp_path: Path, sandbox: object) -> None:
    """A float named `wall` documented in mm, and a PosLength named `thickness` (rejected at registration), are
    unit-suffix violations; `wall_mm: PosLength` is not."""
    bad = _plugin(
        tmp_path,
        "badsuffix",
        _op("badsuffix", "wall: float = 1.2", 'return {"v_mm": wall}', doc_args="wall: wall thickness in mm."),
    )
    assert ("spec", "unit_suffix") in _checks(_kit(bad, "spec"))
    rejected = _plugin(
        tmp_path,
        "badsuffix2",
        _op("badsuffix2", "thickness: PosLength = 1.0", 'return {"v_mm": thickness}', doc_args="thickness: t."),
    )
    report = _kit(rejected, "spec")
    assert ("spec", "unit_suffix") in _checks(report) and not report.ops
    good = _plugin(
        tmp_path,
        "goodsuffix",
        _op("goodsuffix", "wall_mm: PosLength = 1.2", 'return {"v_mm": wall_mm}', doc_args="wall_mm: wall thickness."),
    )
    assert _kit(good, "spec").ok


def test_count_metrics_that_look_dimensional(tmp_path: Path, sandbox: object) -> None:
    """A count metric named `gap_size` looks dimensional (a warning); `z_gap_min_layers` counts layers and does
    not."""

    def warned(stem: str, key: str, unit: str = "count") -> list[str]:
        returns = f'{{"{key}": Metric("{unit}", "a count or multiplier")}}'
        path = _plugin(tmp_path, stem, _op(stem, "", f'return {{"{key}": 1}}', returns=returns))
        report = _kit(path, "spec")
        assert report.ok
        return [p.msg for p in report.problems if p.check == "unit_suffix"]

    assert warned("countbad", "gap_size") == ["metric 'gap_size' looks dimensional (gap) but has no unit suffix"]
    assert warned("countgood", "z_gap_min_layers") == []
    assert warned("countzones", "thick_zones") == []
    assert warned("loadfactors", "load_factors", "factor") == []
    assert warned("loadfactor", "load_factor", "factor") == []
    assert warned("usdframe", "time_code", "factor") == []
    assert warned("duration", "elapsed_time", "factor")
    assert warned("timecount", "time_code", "count")
    assert warned("loadcount", "load_factor")
    assert warned("badfactor", "load_size", "factor")
    assert warned("badzones", "thick_zones", "factor")


def test_reserved_parameter_name(tmp_path: Path, sandbox: object) -> None:
    """A parameter named `detail` (a call option) is rejected; the same op with `level` loads and passes."""
    bad = _plugin(
        tmp_path,
        "badreserved",
        _op("badreserved", 'detail: str = "x"', 'return {"v_mm": 1.0}', doc_args="detail: what to show."),
    )
    report = _kit(bad, "spec")
    assert ("spec", "reserved_param") in _checks(report)
    good = _plugin(
        tmp_path,
        "goodreserved",
        _op("goodreserved", 'level: str = "x"', 'return {"v_mm": 1.0}', doc_args="level: what to show."),
    )
    assert _kit(good, "spec").ok


def test_module_level_heavy_import(tmp_path: Path, sandbox: object) -> None:
    """`import yaml` at module level is a heavy import; inside the function it is not."""
    bad = _plugin(tmp_path, "badheavy", "import yaml  # noqa: F401\n\n" + _op("badheavy", "", 'return {"v_mm": 1.0}'))
    assert ("import", "heavy_import") in _checks(_kit(bad, "import"))
    good = _plugin(tmp_path, "goodheavy", _op("goodheavy", "", 'import yaml  # noqa: F401\nreturn {"v_mm": 1.0}'))
    assert _kit(good, "import").ok


def test_heavy_import_in_cli_command_module(tmp_path: Path) -> None:
    """A CLI command module with a module-level `import yaml` is flagged; the lazy version is clean."""
    command = """\
        \"\"\"cadforai demo: a command module.\"\"\"
        from __future__ import annotations

        import argparse
        {top}
        NAME = "demo"
        HELP = "a demo command"


        def add_arguments(p: argparse.ArgumentParser) -> None:
            p.add_argument("--x")


        def run(args: argparse.Namespace) -> int:
            {inner}
            return 0
        """
    bad = tmp_path / "badcmd.py"
    bad.write_text(textwrap.dedent(command.format(top="import yaml", inner="pass")), encoding="utf-8")
    good = tmp_path / "goodcmd.py"
    good.write_text(textwrap.dedent(command.format(top="", inner="import yaml  # noqa: F401")), encoding="utf-8")
    found = check_import([("kit_badcmd", bad), ("kit_goodcmd", good), "cad_for_ai.cli.commands.plugin"])
    assert [p.check for p in found["kit_badcmd"]] == ["heavy_import"]
    assert found["kit_goodcmd"] == []
    assert found["cad_for_ai.cli.commands.plugin"] == []


def test_output_on_file_descriptor_1(tmp_path: Path, sandbox: object) -> None:
    """print() and os.write(1, ...) inside an op are caught; the silent op passes."""
    bad = _plugin(tmp_path, "badprint", _op("badprint", "", 'print("hello")\nreturn {"v_mm": 1.0}'))
    assert ("run", "stdout") in _checks(_kit(bad, "run"))
    raw = _plugin(tmp_path, "badfd", _op("badfd", "", 'os.write(1, b"raw")\nreturn {"v_mm": 1.0}'))
    assert ("run", "stdout") in _checks(_kit(raw, "run"))
    good = _plugin(tmp_path, "goodprint", _op("goodprint", "", 'return {"v_mm": 1.0}'))
    assert _kit(good, "run").ok


def test_raw_exception_on_bad_input(tmp_path: Path, sandbox: object) -> None:
    """An op indexing an empty outline raises IndexError (E_INTERNAL) on the bad input 'empty'; the repaired op
    raises a registered code with a fix."""
    signature = "points_mm: list[Point2]"
    examples = '[{"params": {"points_mm": [[0, 0], [10, 0], [10, 10]]}}]'
    bad = _plugin(
        tmp_path,
        "badraw",
        _op("badraw", signature, 'return {"v_mm": points_mm[0][0]}', examples=examples, doc_args="points_mm: outline."),
    )
    report = _kit(bad, "errors")
    assert ("errors", "raw_exception") in _checks(report)
    good = _plugin(
        tmp_path,
        "goodraw",
        _op(
            "goodraw",
            signature,
            """
            if not points_mm:
                raise CadError("E_PARAM_RANGE", "the outline is empty", "pass at least one point", param="points_mm")
            return {"v_mm": points_mm[0][0]}
            """,
            examples=examples,
            doc_args="points_mm: outline.",
        ),
    )
    assert _kit(good, "errors").ok


def test_missing_fix_is_an_error_problem(tmp_path: Path, sandbox: object) -> None:
    """A CadError without a fix on bad input is reported (every raise site supplies a fix)."""
    path = _plugin(
        tmp_path,
        "badfix",
        _op(
            "badfix",
            "points_mm: list[Point2]",
            """
            if not points_mm:
                raise CadError("E_PARAM_RANGE", "the outline is empty")
            return {"v_mm": points_mm[0][0]}
            """,
            examples='[{"params": {"points_mm": [[0, 0], [1, 0], [1, 1]]}}]',
            doc_args="points_mm: outline.",
        ),
    )
    assert ("errors", "no_fix") in _checks(_kit(path, "errors"))


def test_nondeterminism(tmp_path: Path, sandbox: object) -> None:
    """random.random() makes two runs differ; ctx.rng (seeded per call key) does not."""
    returns = '{"v_mm": Metric("mm", "a length"), "jitter": Metric("factor", "a random number")}'
    bad = _plugin(
        tmp_path, "badrandom", _op("badrandom", "", 'return {"v_mm": 1.0, "jitter": random.random()}', returns=returns)
    )
    assert ("run", "nondeterministic") in _checks(_kit(bad, "run"))
    good = _plugin(
        tmp_path,
        "goodrandom",
        _op("goodrandom", "ctx: Ctx", 'return {"v_mm": 1.0, "jitter": ctx.rng.random()}', returns=returns),
    )
    assert _kit(good, "run").ok


def test_oversized_envelope(tmp_path: Path, sandbox: object) -> None:
    """A priority-0 text metric of 4000 characters cannot shrink below 600 tokens; a short one fits."""
    returns = '{"report": Metric("str", "a report", priority=0)}'
    bad = _plugin(tmp_path, "badbig", _op("badbig", "", 'return {"report": "x" * 4000}', returns=returns))
    assert ("run", "envelope_budget") in _checks(_kit(bad, "run"))
    good = _plugin(tmp_path, "goodbig", _op("goodbig", "", 'return {"report": "short"}', returns=returns))
    assert _kit(good, "run").ok


def test_undeclared_metric(tmp_path: Path, sandbox: object) -> None:
    """Returning a key that `returns` does not declare is caught; declaring it repairs the op."""
    bad = _plugin(tmp_path, "badmetric", _op("badmetric", "", 'return {"v_mm": 1.0, "extra": 2}'))
    assert ("run", "undeclared_metric") in _checks(_kit(bad, "run"))
    good = _plugin(
        tmp_path,
        "goodmetric",
        _op(
            "goodmetric",
            "",
            'return {"v_mm": 1.0, "extra": 2}',
            returns='{"v_mm": Metric("mm", "a length"), "extra": Metric("count", "n")}',
        ),
    )
    assert _kit(good, "run").ok


def test_unregistered_code(tmp_path: Path, sandbox: object) -> None:
    """A literal error code and a finding code that nobody registers are caught in the source (even on a branch
    the examples do not reach) and at run time; registering them repairs the op."""
    body = """
        if x_mm > 100:
            raise CadError("E_X_{stem}_NOPE", "too large", "pass x_mm <= 100", param="x_mm")
        found = [Finding("X_{stem}_SPOT", "warn")] if x_mm > 50 else []
        return Result(data={{"v_mm": x_mm}}, findings=found)
        """
    examples = '[{"params": {"x_mm": 10}}, {"params": {"x_mm": 200}}]'
    bad = _plugin(
        tmp_path,
        "badcode",
        _op("badcode", "x_mm: PosLength = 10", body.format(stem="BADCODE"), examples=examples, doc_args="x_mm: size."),
    )
    report = _kit(bad, "spec", "run")
    assert ("spec", "code") in _checks(report)
    assert ("run", "unregistered_code") in _checks(report)
    registration = (
        'register_error("E_X_GOODCODE_NOPE", exit=2, fix="pass x_mm <= 100", doc="x_mm too large")\n'
        "from cad_for_ai.plugin import register_finding\n"
        'register_finding("X_GOODCODE_SPOT", unit="count", doc="a spot")\n\n'
    )
    examples = '[{"params": {"x_mm": 10}}, {"params": {"x_mm": 60}}]'
    good = _plugin(
        tmp_path,
        "goodcode",
        registration
        + _op(
            "goodcode", "x_mm: PosLength = 10", body.format(stem="GOODCODE"), examples=examples, doc_args="x_mm: size."
        ),
    )
    assert _kit(good, "spec", "run").ok


def test_interface_without_a_case(tmp_path: Path, sandbox: object) -> None:
    """A planned op declared with @op (no acceptance case) and an @interface with an empty acceptance list are
    caught; an @interface with an analytic Case passes."""
    bad = _plugin(tmp_path, "badiface", _op("badiface", "", "", extra=', stability="planned"', examples="[]"))
    assert ("spec", "interface_case") in _checks(_kit(bad, "spec"))
    empty = _plugin(
        tmp_path,
        "badiface2",
        """
        @interface("x.badiface2.op", version="1.0.0", returns={"v_mm": Metric("mm", "a length")}, acceptance=[])
        def wanted(x_mm: PosLength = 1.0) -> Result:
            \"\"\"A wanted op.

            Args:
                x_mm: size.
            \"\"\"
        """,
    )
    assert ("spec", "interface_case") in _checks(_kit(empty, "spec"))
    good = _plugin(
        tmp_path,
        "goodiface",
        """
        @interface("x.goodiface.op", version="1.0.0", returns={"v_mm": Metric("mm", "a length")},
                   acceptance=[Case(params={"x_mm": 2}, expect={"v_mm": (2.0, 1e-9)}, derivation="identity")])
        def wanted(x_mm: PosLength = 1.0) -> Result:
            \"\"\"A wanted op.

            Args:
                x_mm: size.
            \"\"\"
        """,
    )
    assert _kit(good, "spec", "schema").ok


def test_undeclared_cross_package_call() -> None:
    """A literal ctx.call into another package that its `calls` does not list is flagged; a listed call and a
    call to the package's own op pass (repository mode, packages as in work_packages.json)."""
    owners = {"src/ops/a/x.py": "WP-a", "src/ops/b/y.py": "WP-b"}
    op_owner = {"a.one": "WP-a", "b.two": "WP-b", "c.three": "WP-c"}
    calls = {"src/ops/a/x.py": [("a.one", 3), ("b.two", 7), ("c.three", 9)], "src/ops/b/y.py": [("a.one", 4)]}
    found = check_calls(calls, owner_of_file=owners.get, owner_of_op=op_owner.get, allowed={"WP-a": ["b.two"]})
    assert [(p.check, p.target) for p in found] == [
        ("undeclared_call", "src/ops/a/x.py:9"),
        ("undeclared_call", "src/ops/b/y.py:4"),
    ]
    fixed = check_calls(
        calls,
        owner_of_file=owners.get,
        owner_of_op=op_owner.get,
        allowed={"WP-a": ["b.two", "c.three"], "WP-b": ["a.one"]},
    )
    assert fixed == []


def test_call_to_an_unknown_op_in_a_plugin(tmp_path: Path, sandbox: object) -> None:
    """In a plugin, a literal ctx.call target must be a registered op; calling the plugin's own op passes."""
    bad = _plugin(tmp_path, "badcall", _op("badcall", "ctx: Ctx", 'return ctx.call("x.nobody.op").data'))
    assert ("calls", "unknown_target") in _checks(_kit(bad, "calls"))
    good_src = _op("goodcall", "ctx: Ctx", 'return {"v_mm": ctx.call("x.goodcall.helper").data["v_mm"]}')
    good_src += "\n\n" + _op("goodcall", "", 'return {"v_mm": 2.0}').replace(
        "x.goodcall.op", "x.goodcall.helper"
    ).replace("def run_op", "def helper")
    good = _plugin(tmp_path, "goodcall", good_src)
    report = _kit(good, "calls", "run")
    assert report.ok, [p.line() for p in report.failures]


def test_silently_empty_result_on_bad_input(tmp_path: Path, sandbox: object) -> None:
    """An area op that answers {"area_mm2": None} for an empty, clockwise or degenerate outline returns ok with
    nothing in it (appendix A: "clockwise outline gave an empty solid"): errors.silent_empty. The repaired op raises
    a registered code with a fix. Example: the triangle (0,0) (10,0) (10,10), shoelace area 10 x 10 / 2 = 50 mm2."""
    signature = "points_mm: list[Point2]"
    examples = '[{"params": {"points_mm": [[0, 0], [10, 0], [10, 10]]}, "expect": {"area_mm2": (50.0, 1e-9)}}]'
    returns = '{"area_mm2": Metric("mm2", "enclosed area")}'
    shoelace = (
        "pts = [tuple(p) for p in points_mm]\n"
        "area = 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))\n"
    )
    bad = _plugin(
        tmp_path,
        "badempty",
        _op(
            "badempty",
            signature,
            shoelace + 'return {"area_mm2": area if len(pts) >= 3 and area > 0 else None}',
            returns=returns,
            examples=examples,
            doc_args="points_mm: outline, counter-clockwise.",
        ),
    )
    report = _kit(bad, "run", "errors")
    assert ("errors", "silent_empty") in _checks(report)
    assert not {c for c in _checks(report) if c[0] == "run"}
    good = _plugin(
        tmp_path,
        "goodempty",
        _op(
            "goodempty",
            signature,
            shoelace
            + "if len(pts) < 3 or area <= 0:\n"
            + '    raise CadError("E_PARAM_RANGE", "the outline is empty, degenerate or clockwise", '
            + '"pass >= 3 points counter-clockwise", param="points_mm")\n'
            + 'return {"area_mm2": area}',
            returns=returns,
            examples=examples,
            doc_args="points_mm: outline, counter-clockwise.",
        ),
    )
    report = _kit(good, "run", "errors")
    assert report.ok, [p.line() for p in report.failures]


def test_silent_empty_judges_values_not_keys() -> None:
    """A result is empty when no metric has a value: None, NaN, inf, "" and empty lists or tables carry none;
    0, False and a table with a row do."""
    from cad_for_ai.plugins.contract import _has_value

    assert not any(_has_value(v) for v in (None, float("nan"), float("inf"), "", [], [None], {"a": None}))
    assert not _has_value({"cols": ["x"], "rows": []})
    assert all(_has_value(v) for v in (0, 0.0, False, "x", [None, 1.0], {"cols": ["x"], "rows": [[1]]}))


def test_heavy_import_through_a_helper_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An op module importing, at module level, a helper that imports yaml at module level loads yaml when it is
    imported: the op module is charged with "yaml via <helper>" although the helper is not a target. A helper
    that imports yaml inside its function leaves the op module clean."""
    (tmp_path / "kit_helper_heavy.py").write_text("import yaml  # noqa: F401\n\n\ndef f():\n    return 1\n")
    (tmp_path / "kit_helper_lazy.py").write_text("def f():\n    import yaml  # noqa: F401\n\n    return 1\n")
    heavy = tmp_path / "kit_opmod_heavy.py"
    heavy.write_text("from kit_helper_heavy import f  # noqa: F401\n", encoding="utf-8")
    lazy = tmp_path / "kit_opmod_lazy.py"
    lazy.write_text("from kit_helper_lazy import f  # noqa: F401\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    found = check_import([("kit_opmod_heavy", heavy), ("kit_opmod_lazy", lazy)])
    assert [p.check for p in found["kit_opmod_heavy"]] == ["heavy_import"]
    assert "yaml via kit_helper_heavy" in found["kit_opmod_heavy"][0].msg
    assert found["kit_opmod_lazy"] == []


def test_the_import_of_cad_for_ai_itself_is_checked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The target cad_for_ai is imported with the blocker in place: a stand-in package cad_for_ai whose __init__
    imports yaml (first on the probe's PYTHONPATH) is charged with yaml. A plugin target checked without the
    cad_for_ai target gets a warning that its own imports of yaml cannot be seen."""
    standin = tmp_path / "standin" / "cad_for_ai"
    standin.mkdir(parents=True)
    (standin / "__init__.py").write_text("import yaml  # noqa: F401\n", encoding="utf-8")
    plain = tmp_path / "kit_plain.py"
    plain.write_text("X = 1\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "standin"))
    found = check_import(["cad_for_ai", ("kit_plain", plain)])
    assert [p.check for p in found["cad_for_ai"]] == ["heavy_import"] and "yaml" in found["cad_for_ai"][0].msg
    assert found["kit_plain"] == []
    alone = check_import([("kit_plain", plain)])["kit_plain"]
    assert [(p.check, p.sev) for p in alone] == [("heavy_import", "warn")]


def test_a_second_run_that_fails_is_nondeterministic(tmp_path: Path, sandbox: object) -> None:
    """An op that counts its calls and fails every second one passes its first run only: run.nondeterministic.
    The same counter without the failure passes."""
    body = """
        CALLS.append(1)
        if {fail} and len(CALLS) % 2 == 0:
            raise CadError("E_PARAM_RANGE", "every second call fails", "call it again", param="x_mm")
        return {{"v_mm": 1.0}}
        """
    bad = _plugin(tmp_path, "badflaky", "CALLS: list = []\n\n\n" + _op("badflaky", "", body.format(fail=True)))
    report = _kit(bad, "run")
    assert ("run", "nondeterministic") in _checks(report)
    assert any("the second failed" in p.msg for p in report.failures)
    good = _plugin(tmp_path, "goodflaky", "CALLS: list = []\n\n\n" + _op("goodflaky", "", body.format(fail=False)))
    assert _kit(good, "run").ok


def test_nonfinite_metric_on_an_example(tmp_path: Path, sandbox: object) -> None:
    """A metric that is NaN on the op's own example (the core replaces it by null with W_NONFINITE) is a run
    failure; the op that returns the angle 90 deg passes."""
    returns = '{"angle_deg": Metric("deg", "an angle")}'
    bad = _plugin(tmp_path, "badnan", _op("badnan", "", 'return {"angle_deg": float("nan")}', returns=returns))
    assert ("run", "nonfinite") in _checks(_kit(bad, "run"))
    good = _plugin(tmp_path, "goodnan", _op("goodnan", "", 'return {"angle_deg": 90.0}', returns=returns))
    assert _kit(good, "run").ok


def test_plugin_codes_use_the_plugin_prefix(tmp_path: Path, sandbox: object) -> None:
    """A plugin registers its codes in its own namespace (section 4.8): E_X_<PLUGIN>_*, W_X_<PLUGIN>_* and
    findings X_<PLUGIN>_*. E_KITPFX_BAD, KITPFX_LONG and a built-in domain's prefix (FDM_...) are flagged; the
    same plugin with E_X_KITPFXGOOD_BAD and X_KITPFXGOOD_LONG passes. Core codes it only raises are not its own."""
    body = """
        if x_mm > 100:
            raise CadError("{error}", "too large", "pass x_mm <= 100", param="x_mm")
        if x_mm > 90:
            raise CadError("E_PARAM_RANGE", "too large", "pass x_mm <= 90", param="x_mm")
        return {{"v_mm": x_mm}}
        """
    registrations = (
        'register_error("{error}", exit=2, fix="pass x_mm <= 100", doc="x_mm too large")\n'
        "from cad_for_ai.plugin import register_finding\n"
        'register_finding("{finding}", unit="mm", doc="too long")\n'
        "{extra}\n\n"
    )

    def plugin(stem: str, error: str, finding: str, extra: str = "") -> Path:
        source = registrations.format(error=error, finding=finding, extra=extra)
        source += _op(stem, "x_mm: PosLength = 10", body.format(error=error), doc_args="x_mm: size.")
        return _plugin(tmp_path, stem, source)

    bad = plugin("kitpfx", "E_KITPFX_BAD", "KITPFX_LONG", 'register_finding("FDM_KITPFX_ISLAND", unit="mm", doc="x")')
    report = _kit(bad, "spec")
    msgs = [p.msg for p in report.failures if p.check == "code_namespace"]
    assert len(msgs) == 3, [p.line() for p in report.problems]
    assert any("E_KITPFX_BAD" in m and "E_X_KITPFX_<NAME>" in m for m in msgs)
    assert any("FDM_KITPFX_ISLAND" in m for m in msgs) and any("KITPFX_LONG" in m for m in msgs)
    good = plugin("kitpfxgood", "E_X_KITPFXGOOD_BAD", "X_KITPFXGOOD_LONG")
    assert _kit(good, "spec").ok


def test_output_left_in_the_real_stdout_buffer(tmp_path: Path, sandbox: object) -> None:
    """Text written to sys.__stdout__ without a newline stays in Python's buffer until a flush; the run area
    flushes it while the capture is in place, so it is caught too."""
    body = 'import sys\nif sys.__stdout__ is not None:\n    sys.__stdout__.write("noise")\nreturn {"v_mm": 1.0}'
    bad = _plugin(tmp_path, "baddunder", _op("baddunder", "", body))
    assert ("run", "stdout") in _checks(_kit(bad, "run"))


def test_interface_cases_need_analytic_numbers(tmp_path: Path, sandbox: object) -> None:
    """An @interface whose expected value is not a number ("about two" for v_mm) or not finite, or a non-number
    with a tolerance, has no analytic case: spec.interface_case. An exact string next to a number is allowed."""

    def iface(stem: str, expect: str) -> Path:
        returns = '{"v_mm": Metric("mm", "a length"), "kind": Metric("str", "a kind")}'
        return _plugin(
            tmp_path,
            stem,
            f"""
            @interface("x.{stem}.op", version="1.0.0", returns={returns},
                       acceptance=[Case(params={{"x_mm": 2}}, expect={expect}, derivation="identity")])
            def wanted(x_mm: PosLength = 1.0) -> Result:
                \"\"\"A wanted op.

                Args:
                    x_mm: size.
                \"\"\"
            """,
        )

    for stem, expect in (
        ("badcase1", '{"v_mm": ("about two", 0.1)}'),
        ("badcase2", '{"v_mm": (float("nan"), 0.1)}'),
        ("badcase3", '{"v_mm": (2.0, 1e-9), "kind": ("flat", 0.5)}'),
        ("badcase4", '{"kind": ("flat", 0.0)}'),
    ):
        report = _kit(iface(stem, expect), "spec")
        assert ("spec", "interface_case") in _checks(report), (stem, [p.line() for p in report.problems])
    assert _kit(iface("goodcase", '{"v_mm": (2.0, 1e-9), "kind": ("flat", 0.0)}'), "spec").ok
