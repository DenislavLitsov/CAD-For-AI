"""Acceptance tests of check.intent (sections 4.10.1 and 8.15) with the measurement, check and FE ops stubbed."""

from __future__ import annotations

from typing import Any

import pytest

from cad_for_ai.core.result import Result
from cad_for_ai.kernel.model import Intent, Provenance
from cad_for_ai.testing import call, envelope, fixture_model, stub_op

_A, _B = "faces(of=box_a)", "faces(of=box_b)"


def _save(
    ws: Any, name: str, intents: tuple[Intent, ...] = (), lineage: tuple[str, ...] = (), fixture: str = "two_boxes"
) -> str:
    model, _ = fixture_model(fixture)
    prov = Provenance(op="mesh.boolean@1.0.0", params_hash="", inputs=(), kernels={}, lineage=lineage)
    model = model.evolve(intents=intents, provenance=prov)
    return str(ws.save(model, name, op="test", result=None))


def _clearance(min_gap: float = 0.35, policy: str | None = None) -> Intent:
    return Intent("hinge1_clearance", "clearance", (_A, _B), {"min_gap_mm": min_gap}, near_policy=policy)


def _rows(res: Any) -> dict[str, dict[str, Any]]:
    table = res.data["intents"]
    return {row[0]: dict(zip(table["cols"], row)) for row in table["rows"]}


def test_load_intent_without_fe_is_incomplete(ws: Any) -> None:
    """Fit passes (measured gap 0.5 >= 0.35) but the load intent has no FE evidence with run_fe=false: verdict
    incomplete, its row unchecked naming fe.voxel_static, and fe.voxel_static never runs (regression R-pipe-0001)."""
    intents = (
        _clearance(),
        Intent("hinge1_load", "load", ("box_b.side[+x]",), {"force_n": [0, 0, -10]}),
        Intent("hinge1_fixed", "fixture", ("box_a.side[-x]",), {}),
    )
    ref = _save(ws, "hinge", intents)
    with (
        stub_op("measure.clearance", returns={"min_gap_mm": 0.5, "interference_mm3": 0.0}) as gaps,
        stub_op("fe.voxel_static", returns={"safety_factor": 3.0}) as fe,
    ):
        res = call("check.intent", model=ref)
    assert res.verdict == "incomplete"
    rows = _rows(res)
    assert rows["hinge1_clearance"]["status"] == "pass"
    assert rows["hinge1_load"]["status"] == "unchecked" and rows["hinge1_load"]["op"] == "fe.voxel_static"
    assert rows["hinge1_fixed"]["status"] == "input"
    assert (res.data["passed"], res.data["unchecked"], res.data["failed"]) == (1, 1, 0)
    assert fe == []
    assert gaps[0]["a"] == f"{ref}::{_A}" and gaps[0]["b"] == f"{ref}::{_B}"


def test_no_intents_names_pip_hinge_from_lineage(ws: Any) -> None:
    """A model without intents is incomplete with W_NO_INTENTS; when its lineage holds print.pip_hinge (an intent
    emitter) the warning names it. (The two models differ in geometry: provenance is not part of a version hash.)"""
    plain = _save(ws, "plain", fixture="cube")
    hinged = _save(ws, "hinged", lineage=("mesh.boolean", "print.pip_hinge"))
    env = envelope("check.intent", model=plain)
    assert env["verdict"] == "incomplete"
    (warn,) = [w for w in env["warn"] if w["code"] == "W_NO_INTENTS"]
    assert "print.pip_hinge" not in warn["msg"]
    env = envelope("check.intent", model=hinged)
    assert env["verdict"] == "incomplete"
    (warn,) = [w for w in env["warn"] if w["code"] == "W_NO_INTENTS"]
    assert "print.pip_hinge" in warn["msg"]
    assert "(no intents)" in env["summary"]


def test_clearance_near_fails_by_near_policy(ws: Any) -> None:
    """A clearance measured at 0.344 against 0.35 with accuracy 0.01: margin 0.344 - 0.35 = -0.006 lies in the band,
    so the kind's near_policy fail makes it fail; the same intent with near_policy warn is near (verdict warn)."""

    def measured(**params: Any) -> Result:
        return Result(data={"min_gap_mm": 0.344, "interference_mm3": 0.0}, accuracy={"abs_mm": 0.01})

    strict = _save(ws, "strict", (_clearance(),))
    lenient = _save(ws, "lenient", (_clearance(policy="warn"),))
    with stub_op("measure.clearance", fn=measured):
        res = call("check.intent", model=strict)
        soft = call("check.intent", model=lenient)
    (check,) = res.checks
    assert check.id == "intent.hinge1_clearance" and check.status == "fail"
    assert check.margin == pytest.approx(-0.006) and check.tol == pytest.approx(0.01)
    assert res.verdict == "fail" and res.data["failed"] == 1
    (soft_check,) = soft.checks
    assert soft_check.status == "near" and soft.verdict == "warn" and soft.data["near"] == 1


def test_negative_control_clearance(ws: Any) -> None:
    """The clearance check fails a known-bad gap (0.2 < 0.35, outside the band) and passes the repaired one (0.5)."""
    ref = _save(ws, "box", (_clearance(),))
    for gap, verdict in ((0.2, "fail"), (0.5, "pass")):
        with stub_op("measure.clearance", returns={"min_gap_mm": gap, "interference_mm3": 0.0}):
            res = call("check.intent", model=ref)
        assert res.verdict == verdict
    # The intents that hold are counted, not listed one by one. The pass still shows what it rests on.
    assert [(c.id, c.status, c.value, c.limit) for c in res.checks] == [("intent.passed", "pass", 1, 1)]


def test_a_measured_dimension_alone_is_no_pass(ws: Any) -> None:
    """A dimension without a nominal is reported, not compared: there is no verdict and no check."""
    width = Intent("width", "dimension", ("box.side[-x]", "box.side[+x]"), {}, "info")
    ref = _save(ws, "box", (width,))
    with stub_op("measure.distance", returns={"distance_mm": 20.0}):
        res = call("check.intent", model=ref)
    assert res.data["measured"] == 1 and res.verdict is None and res.checks == []


def test_compiles_kinds_to_their_ops(ws: Any) -> None:
    """Each built-in kind compiles to its op (table of section 4.10.1) with the intent's targets and params:
    min_wall -> measure.thickness, max_mass -> measure.mass, envelope -> measure.bbox (per axis), fit -> fit.check,
    symmetry -> measure.symmetry (plane yz), z_gap_layers -> check.fdm between, contact -> measure.clearance,
    min_radius -> measure.curvature, draft -> measure.draft, dimension -> measure.distance, assert -> its op;
    joint and toolpath kinds without their evidence stay unchecked naming asm.create and slice.run. measure.symmetry
    is asked for planes within 2 x tol_mm = 0.02 (so a failing plane is listed with its score); the intent's limit
    stays tol_mm. checks lists only the checks that do not pass (the passes are counted in data.passed)."""
    intents = (
        Intent("wall", "min_wall", ("faces(of=box_a)",), {"min_mm": 1.2}),
        Intent("mass", "max_mass", ("all",), {"max_g": 5.0, "material": "material:pla"}),
        Intent("size", "envelope", ("all",), {"max_size_mm": [30, 10, None]}),
        Intent("bore", "fit", ("box_a.side[+x]", "box_b.side[-x]"), {"fit": "H7/g6"}),
        Intent("mirror", "symmetry", ("all",), {"plane": "yz", "tol_mm": 0.01}),
        Intent("layers", "z_gap_layers", (_A, _B), {"min_layers": 2}),
        Intent("touch", "contact", (_A, _B), {"max_gap_mm": 0.6}),
        Intent("round", "min_radius", ("box_a.top",), {"min_mm": 1.0}),
        Intent("taper", "draft", ("box_a.side[+x]",), {"min_deg": 1.0, "pull": "+z"}),
        Intent("span", "dimension", ("box_a.side[-x]", "box_b.side[+x]"), {"nominal_mm": 20.5, "plus_mm": 0.1}),
        Intent("rule", "assert", (), {"op": "x.intenttest.rule", "with": {"k": 1}, "assert": ["score >= 2"]}),
        Intent("swing", "stop", (_A, _B), {"joint": "hinge", "at_deg": 90, "tol_deg": 1}),
        Intent("core", "solid_zone", ("box_a.top",), {"direction": [0, 0, 1]}),
    )
    ref = _save(ws, "many", intents)
    planes = {"cols": ["normal", "offset_mm", "score_mm"], "rows": [[[1, 0, 0], 0.0, 0.0], [[0, 0, 1], 5.0, 3.0]]}
    with (
        stub_op("measure.thickness", returns={"min_mm": 10.0}) as thick,
        stub_op("measure.mass", returns={"mass_g": 2.48}) as mass,
        stub_op("measure.bbox", returns={"size_mm": [20.5, 10.0, 10.0]}) as bbox,
        stub_op("fit.check", returns={"hole_ok": True, "shaft_ok": True}) as fit,
        stub_op("measure.symmetry", returns={"planes": planes}) as sym,
        stub_op("check.fdm", returns={"z_gap_min_layers": 3}) as fdm,
        stub_op("measure.clearance", returns={"min_gap_mm": 0.5, "interference_mm3": 0.0}) as clr,
        stub_op("measure.curvature", returns={"min_concave_radius_mm": None}) as curv,
        stub_op(
            "measure.draft",
            returns={"min_draft_deg": 0.0, "faces": {"cols": ["ref", "min_deg"], "rows": [["box_a.side[+x]", 2.0]]}},
        ),
        stub_op("measure.distance", returns={"distance_mm": 20.5}) as dist,
        stub_op("x.intenttest.rule", returns={"score": 3}) as rule,
    ):
        res = call("check.intent", model=ref)
    rows = _rows(res)
    assert thick[0]["model"] == ref and thick[0]["region"] == "faces(of=box_a)" and thick[0]["limit_mm"] == 1.2
    assert mass[0] == {"model": ref, "material": "material:pla"} or mass[0]["material"] == "material:pla"
    assert bbox and fit[0]["fit"] == "H7/g6" and fit[0]["hole"] == f"{ref}::box_a.side[+x]"
    assert sym[0]["tol_mm"] == pytest.approx(0.02)
    assert fdm[0]["between"] == [_A, _B] and fdm[0]["z_gap_layers"] == 2
    assert clr[0]["a"] == f"{ref}::{_A}"
    assert curv[0]["target"] == f"{ref}::box_a.top"
    assert dist[0]["a"] == f"{ref}::box_a.side[-x]"
    assert rule[0] == {"k": 1}
    expected = {
        "wall": "pass",
        "mass": "pass",
        "size": "pass",
        "bore": "pass",
        "mirror": "pass",
        "layers": "pass",
        "touch": "pass",
        "round": "pass",
        "taper": "pass",
        "span": "pass",
        "rule": "pass",
        "swing": "unchecked",
        "core": "unchecked",
    }
    assert {k: v["status"] for k, v in rows.items()} == expected
    assert rows["swing"]["op"] == "asm.create" and rows["core"]["op"] == "slice.run"
    assert res.verdict == "incomplete"
    assert res.checks == [] and res.data["passed"] == 11 and res.data["unchecked"] == 2
    assert rows["size"]["value"] == pytest.approx(20.5) and rows["size"]["limit"] == 30
    assert rows["round"]["status"] == "pass"  # no concave radius at all: inf >= 1.0


def test_fe_case_runs_once_for_loads_and_deflection(ws: Any) -> None:
    """With run_fe a load case runs fe.voxel_static once: the fixture intent holds box_a.side[-x], the load pushes
    box_b.side[+x]; the load passes at safety_factor 2.5 >= 1 and the max_deflection intent at 0.3 <= 0.5 mm."""
    intents = (
        Intent("held", "fixture", ("box_a.side[-x]",), {}),
        Intent("push", "load", ("box_b.side[+x]",), {"force_n": [-10, 0, 0]}),
        Intent("sag", "max_deflection", ("box_b.top",), {"max_mm": 0.5}),
    )
    ref = _save(ws, "loaded", intents)
    with stub_op("fe.voxel_static", returns={"safety_factor": 2.5, "max_disp_mm": 0.3}) as fe:
        res = call("check.intent", model=ref, run_fe=True)
    assert len(fe) == 1
    assert fe[0]["fixtures"] == ["box_a.side[-x]"]
    assert fe[0]["loads"] == [{"at": "box_b.side[+x]", "force_n": [-10, 0, 0]}]
    rows = _rows(res)
    assert rows["push"]["status"] == "pass" and rows["sag"]["status"] == "pass" and rows["held"]["status"] == "input"
    assert res.verdict == "pass"
    with stub_op("fe.voxel_static", returns={"safety_factor": 0.8, "max_disp_mm": 0.9}):
        weak = call("check.intent", model=ref, run_fe=True)
    assert weak.verdict == "fail" and weak.data["failed"] == 2


def test_toolpath_and_kinds_filter(ws: Any) -> None:
    """With gcode a solid_zone runs gcode.coverage on its region with the load direction (fill 0.95 >= 0.9, along
    0.8 >= 0.7: pass); kinds limits the check to the named kinds. Where gcode.coverage is installed, stub_op records
    its parameters coerced against the real op, so load_dir arrives as a Dir3 tuple (0.0, 0.0, 1.0): compared as a
    list."""
    intents = (_clearance(), Intent("neck", "solid_zone", ("box_a.top",), {"direction": [0, 0, 1]}))
    ref = _save(ws, "neck", intents)
    with (
        stub_op("gcode.coverage", returns={"fill_min_ratio": 0.95, "along_min_ratio": 0.8}) as cov,
        stub_op("measure.clearance", returns={"min_gap_mm": 0.5, "interference_mm3": 0.0}) as clr,
    ):
        res = call("check.intent", model=ref, gcode="fixture:cube", kinds=["solid_zone"])
    assert cov[0]["toolpath"] == "fixture:cube" and cov[0]["zones"] == ["box_a.top"]
    assert list(cov[0]["load_dir"]) == [0, 0, 1]
    assert clr == []
    assert list(_rows(res)) == ["neck"] and res.verdict == "pass"


def test_lifted_part_intent_runs_on_the_part(ws: Any) -> None:
    """An assembly carrying a lifted part intent (min_wall on lid/lid.top, as asm.create lifts it) checks it on the
    lid's own model: measure.thickness gets model=lid@v1 and region lid.top, not the assembly."""
    from cad_for_ai.kernel.asm import AsmModel, PartRef

    cube, _ = fixture_model("cube")
    lid = ws.save(cube.evolve(), "lid", op="test", result=None)
    wall = Intent("lid_wall", "min_wall", ("lid/cube.top",), {"min_mm": 1.2})
    asm = AsmModel(parts={"lid": PartRef(lid.hash, str(lid))}, intents=(wall,))
    ref = str(ws.save(asm, "pair", op="test", result=None))
    with stub_op("measure.thickness", returns={"min_mm": 2.0}) as walls:
        res = call("check.intent", model=ref)
    (params,) = walls  # the stub records the real op's defaults too when that op is installed
    assert {k: params[k] for k in ("model", "limit_mm", "region")} == {
        "model": "lid@v1",
        "limit_mm": 1.2,
        "region": "cube.top",
    }
    assert _rows(res)["lid_wall"]["status"] == "pass" and res.verdict == "pass"


def test_a_requirement_that_cannot_be_judged_tells_why(ws: Any) -> None:
    """Models of earlier versions can hold a requirement on a metric that does not exist, and an op can fail. Neither is
    a fault of the part: the row is `error` with a code instead of a value, and the summary gives the reason."""
    rule = {"op": "measure.summary", "assert": ["volume_mm3 >= 1", "volum_mm3 >= 900"]}
    ref = _save(ws, "typo", (Intent("size", "assert", (), rule),), fixture="cube")
    env = envelope("check.intent", model=ref)
    row = dict(zip(env["data"]["intents"]["cols"], env["data"]["intents"]["rows"][0]))
    assert row == {
        "intent": "size", "kind": "assert", "status": "error", "value": "E_EXPR_INVALID", "limit": None,
        "op": "measure.summary",
    }  # fmt: skip
    assert "unknown name 'volum_mm3' (did you mean volume_mm3?)" in env["summary"], env["summary"]
    assert env["verdict"] == "fail" and env["data"]["failed"] == 1 and "1 error" in env["summary"]
    (check,) = env["checks"]["rows"]  # the assertion that holds is not listed
    assert check[:4] == ["intent.size.1", "fail", "E_EXPR_INVALID", "ok"]
    gone = Intent("gone", "assert", (), {"op": "measure.summary", "with": {"model": "rodd"}, "assert": ["ok"]})
    env = envelope("check.intent", model=_save(ws, "gone", (gone,), fixture="cube"))
    assert env["data"]["intents"]["rows"][0][2:4] == ["error", "E_REF_NOT_FOUND"] and "'rodd'" in env["summary"]


def test_a_requirement_on_a_recipe_whose_step_did_not_run(ws: Any) -> None:
    """The recipe of a requirement answers although one of its steps finds no model. `ok` is true of that answer, but it
    says nothing about the part: the row is `error` with the code and the reason of the step."""
    steps = {"wall": {"op": "measure.thickness", "with": {"model": "covr", "limit_mm": 2}}, "size": _SIZE}
    recipe = {"op": "design.run", "with": {"steps": steps}}
    asked = {"runs": ["ok", "len(findings) == 0"], "clean": ["'W_X' not in warn"], "fails": ["verdict == 'fail'"]}
    intents = tuple(Intent(name, "assert", (), {**recipe, "assert": wanted}) for name, wanted in asked.items())
    env = envelope("check.intent", model=_save(ws, "recipes", intents, fixture="cube"))
    rows = {row[0]: row[2:4] for row in env["data"]["intents"]["rows"]}
    assert rows == {
        "runs": ["error", "E_REF_NOT_FOUND"],
        "clean": ["error", "E_REF_NOT_FOUND"],
        "fails": ["pass", True],
    }
    assert "step wall: E_REF_NOT_FOUND: " in env["summary"] and "covr" in env["summary"], env["summary"]


_SIZE = {"op": "measure.volume", "with": {"model": "fixture:cube"}}


def test_missing_op(ws: Any) -> None:
    """An intent whose op cannot run here is unchecked naming that op, never a failure: an assert intent on an op
    that is not installed (E_OP_UNKNOWN, found by the serial lookup before the parallel calls) and one whose op is a
    reserved contract (E_NOT_IMPLEMENTED when called). Nothing was measured, so the verdict is incomplete and
    failed stays 0. A load intent without force_n or pressure_mpa is unchecked naming model.intent."""
    from cad_for_ai.core.errors import CadError

    def planned(**params: Any) -> Any:
        raise CadError("E_NOT_IMPLEMENTED", "a reserved contract", "install a plugin that implements it")

    intents = (
        Intent("gone", "assert", (), {"op": "x.intenttest.absent", "assert": ["score >= 2"]}),
        Intent("later", "assert", (), {"op": "x.intenttest.planned", "assert": ["score >= 2"]}),
        Intent("held", "fixture", ("box_a.side[-x]",), {}),
        Intent("push", "load", ("box_b.side[+x]",), {}),
    )
    ref = _save(ws, "absent", intents)
    with stub_op("x.intenttest.planned", fn=planned), stub_op("fe.voxel_static", returns={"safety_factor": 2.0}) as fe:
        res = call("check.intent", model=ref, run_fe=True)
    rows = _rows(res)
    assert (rows["gone"]["status"], rows["gone"]["op"]) == ("unchecked", "x.intenttest.absent")
    assert (rows["later"]["status"], rows["later"]["op"]) == ("unchecked", "x.intenttest.planned")
    assert (rows["push"]["status"], rows["push"]["op"]) == ("unchecked", "model.intent")
    assert res.verdict == "incomplete" and res.data["failed"] == 0 and res.data["unchecked"] == 3 and fe == []


def test_symmetry(ws: Any) -> None:
    """A symmetry intent (plane yz, tol_mm 0.1) asks measure.symmetry for planes within 2 x 0.1 = 0.2 mm, whose
    accuracy is that 0.2 plus twice the chord (0 on a mesh); the near band is the chord part, at least tol / 10 =
    0.01. A perfect plane (score 0, margin 0.1) passes (it used to be near forever, the band being the limit);
    0.095 is near (|margin| 0.005 <= 0.01); 0.15 fails."""
    intents = (Intent("mirror", "symmetry", ("all",), {"plane": "yz", "tol_mm": 0.1}),)
    ref = _save(ws, "mirrored", intents, fixture="box")

    def planes(score: float) -> Any:
        rows = [[[1.0, 0.0, 0.0], 0.0, score]]
        table = {"cols": ["normal", "offset_mm", "score_mm"], "rows": rows}
        return lambda **params: Result(data={"planes": table}, accuracy={"abs_mm": 0.2})

    for score, status, verdict in ((0.0, "pass", "pass"), (0.095, "near", "warn"), (0.15, "fail", "fail")):
        with stub_op("measure.symmetry", fn=planes(score)) as sym:
            res = call("check.intent", model=ref)
        assert sym[0]["tol_mm"] == pytest.approx(0.2)
        assert _rows(res)["mirror"]["status"] == status, score
        assert res.verdict == verdict, score


def test_kinds_keep_fixtures(ws: Any) -> None:
    """kinds=["load"] still holds the part by its fixture intents (they used to be filtered out, leaving the load
    unchecked "no fixture intent"): fe.voxel_static runs with the fixture, the load passes at safety_factor 3 >= 1,
    and only the requested kind is reported."""
    intents = (
        Intent("base", "fixture", ("box_a.side[-x]",), {}),
        Intent("push", "load", ("box_b.side[+x]",), {"force_n": [-5, 0, 0]}),
        Intent("gap", "clearance", (_A, _B), {"min_gap_mm": 0.3}),
    )
    ref = _save(ws, "held", intents)
    with stub_op("fe.voxel_static", returns={"safety_factor": 3.0}) as fe, stub_op("measure.clearance") as clr:
        res = call("check.intent", model=ref, kinds=["load"], run_fe=True)
    assert fe[0]["fixtures"] == ["box_a.side[-x]"] and clr == []
    assert list(_rows(res)) == ["push"] and _rows(res)["push"]["status"] == "pass" and res.verdict == "pass"


def test_many_intents(ws: Any) -> None:
    """A dimension intent without a nominal reports the measured 20.5 mm as status measured (compared with nothing,
    never a pass); one with nominal 25 +0.1 measured at 20.5 fails on its lower bound, and its row shows that check's
    limit 24.9 (25 - 0.1 with minus_mm 0.1); with 16 envelope intents of which the last fails (10 > 5 mm), the rows
    are worst first and the passing checks are counted, not listed, so the envelope stays within 600 tokens and
    shows the failure."""
    from cad_for_ai.core.render import estimate_tokens

    span = ("box_a.side[-x]", "box_b.side[+x]")
    intents = (
        Intent("free", "dimension", span, {}),
        Intent("tight", "dimension", span, {"nominal_mm": 25.0, "plus_mm": 0.1, "minus_mm": 0.1}),
    )
    ref = _save(ws, "dims", intents)
    with stub_op("measure.distance", returns={"distance_mm": 20.5}):
        res = call("check.intent", model=ref)
    rows = _rows(res)
    assert (rows["free"]["status"], rows["free"]["value"]) == ("measured", 20.5)
    assert (rows["tight"]["status"], rows["tight"]["value"], rows["tight"]["limit"]) == ("fail", 20.5, 24.9)
    assert res.data["measured"] == 1 and res.data["passed"] == 0 and res.data["failed"] == 1
    many = tuple(Intent(f"env{i}", "envelope", ("all",), {"max_size_mm": [30, 30, 30]}) for i in range(15)) + (
        Intent("env15", "envelope", ("all",), {"max_size_mm": [5, 30, 30]}),
    )
    big = _save(ws, "boxes", many)
    with stub_op("measure.bbox", returns={"size_mm": [10.0, 10.0, 10.0]}):
        env = envelope("check.intent", model=big)
    assert env["verdict"] == "fail" and env["data"]["intents"]["rows"][0][:3] == ["env15", "envelope", "fail"]
    assert [r[0] for r in env["checks"]["rows"]] == ["intent.env15"]
    assert "env15: 10 mm vs 5 mm" in env["summary"]
    from cad_for_ai.core.render import dumps

    assert estimate_tokens(dumps(env)) <= 600


@pytest.mark.brep
def test_requirements_stored_with_the_name_of_their_part(ws: Any) -> None:
    """Older versions stored the part's name with a target ("bar@v1::box.top"). It means the part that has the
    requirement, whatever it is called now: the length of the bar is 40 mm and its volume 9.6 cm3."""
    bar, _ = fixture_model("box", x_mm=40, y_mm=24, z_mm=10, kernel="brep")
    tol = {"plus_mm": 0.1, "minus_mm": 0.1}
    old = bar.evolve(
        intents=(
            Intent("long", "dimension", ("bar@v1::box.side[-x]", "bar::box.side[+x]"), {"nominal_mm": 40, **tol}),
            Intent("high", "dimension", ("bar@v1::box.bottom", "bar::box.top"), {"nominal_mm": 12, **tol}),
            Intent("wall", "min_wall", ("bar::box.top",), {"min_mm": 9.9}),
        )
    )
    ws.save(old, "beam", op="test", result=None)
    rows = {row[0]: row for row in call("check.intent", model="beam").data["intents"]["rows"]}
    assert (rows["long"][2], rows["long"][3]) == ("pass", pytest.approx(40))
    assert (rows["high"][2], rows["high"][3]) == ("fail", pytest.approx(10))  # negative control: it is 10 mm high
    assert (rows["wall"][2], rows["wall"][3]) == ("pass", pytest.approx(10, rel=1e-3))


@pytest.mark.brep
def test_a_requirement_on_two_parts_is_not_read_as_one_on_this_part(ws: Any) -> None:
    """Older versions also took a face of another part as the second target. The lid lies 0.5 mm above the base, so 1 mm
    between the two is not there; between two faces of the base itself it would be. The check says that it cannot tell, and
    how it can."""
    for name, z in (("base", 10), ("lid", 4)):
        ws.save(fixture_model("box", x_mm=40, y_mm=24, z_mm=z, kernel="brep")[0], name, op="test", result=None)
    call("model.transform", model="lid", translate_mm=[0, 0, 10.5], save_as="lid")
    gap = {"min_gap_mm": 1.0}
    old = ws.load("base").evolve(
        intents=(
            Intent("gap", "clearance", ("box.top", "lid::box.bottom"), gap),
            Intent("both", "clearance", ("base::box.top", "lid@v2::box.bottom"), gap),
            Intent("since", "dimension", ("base@v1::box.top", "base@v2::box.top"), {"nominal_mm": 0}),
            Intent("foot", "fixture", ("box.bottom",), {}),
            Intent("push", "load", ("box.top", "lid::box.top"), {"force_n": [0, 0, -10]}),
        )
    )
    ws.save(old, "old", op="test", result=None)
    checked = call("check.intent", model="old", run_fe=True)
    rows = _rows(checked)
    assert checked.verdict == "incomplete"
    for key in ("gap", "both", "since", "push"):
        assert (rows[key]["status"], rows[key]["op"]) == ("unchecked", "asm.create"), key
    said = checked.summary
    assert "the targets name another model (box.top, lid::box.bottom)" in said
    # what the text advises works, and finds the gap
    call("asm.create", parts={"base": "base", "lid": "lid"}, save_as="rig")
    made = call("model.intent", model="rig", kind="clearance", targets=["base/box.top", "lid/box.bottom"], params=gap)
    ws.save(made.models["out"], "rig", op="test", result=None)
    found = _rows(call("check.intent", model="rig"))["clearance_1"]
    assert (found["status"], found["value"]) == ("fail", pytest.approx(0.5))


@pytest.mark.brep
def test_a_requirement_on_another_part_only(ws: Any) -> None:
    """Older versions also stored a requirement with the base whose targets are all on the lid. The base is 10 mm high and
    the lid 2 mm: read on the base, the wall of 3 mm would pass. It counts as not checked. The same requirements of the lid
    are checked after a cut, under whatever name."""
    for name, z in (("base", 10), ("lid", 2)):
        ws.save(fixture_model("box", x_mm=40, y_mm=24, z_mm=z, kernel="brep")[0], name, op="test", result=None)
    tol = {"plus_mm": 0.1, "minus_mm": 0.1}
    on_lid = (
        Intent("wall", "min_wall", ("lid::box.top",), {"min_mm": 3}),
        Intent("high", "dimension", ("lid::box.top", "lid@v1::box.bottom"), {"nominal_mm": 2, **tol}),
        Intent("foot", "fixture", ("lid::box.bottom",), {}),
        Intent("push", "load", ("lid::box.top",), {"force_n": [0, 0, -10]}),
    )
    for name in ("base", "lid"):
        old = ws.load(name).evolve(intents=on_lid)
        ws.save(old, f"old_{name}", op="test", result=None, parent=ws.resolve(name).hash)
    checked = call("check.intent", model="old_base", run_fe=True)
    assert checked.verdict == "incomplete" and "the targets name another model (lid::box.top" in checked.summary
    rows = _rows(checked)
    assert {key: rows[key]["status"] for key in ("wall", "high", "push")} == dict.fromkeys(
        ("wall", "high", "push"), "unchecked"
    )
    assert all(rows[key]["value"] is None for key in ("wall", "high", "push"))
    cut = call("part.boolean", a="old_lid", b="fixture:box:x_mm=4,y_mm=6,z_mm=40,kernel=brep", op="cut")
    ws.save(cut.models["out"], "cover", op="test", result=None, parent=ws.resolve("old_lid").hash)
    rows = _rows(call("check.intent", model="cover"))
    assert (rows["high"]["status"], rows["high"]["value"]) == ("pass", pytest.approx(2))
    assert (rows["wall"]["status"], rows["wall"]["value"]) == ("fail", pytest.approx(2, rel=1e-3))


@pytest.mark.brep
def test_a_part_with_older_requirements_in_an_assembly(ws: Any) -> None:
    """The targets get the name of the part in the assembly in front, not beside the name the model once had."""
    bar, _ = fixture_model("box", x_mm=40, y_mm=24, z_mm=10, kernel="brep")
    ends = ("bar::box.side[-x]", "bar@v1::box.side[+x]")
    old = bar.evolve(
        intents=(
            Intent("long", "dimension", ends, {"nominal_mm": 40, "plus_mm": 0.1, "minus_mm": 0.1}),
            Intent("wall", "min_wall", ("bar::box.top",), {"min_mm": 11}),
        ),
        tags={"mount": "bar::box.top"},
    )
    ws.save(old, "beam", op="test", result=None)
    ws.save(bar, "foot", op="test", result=None)
    call("asm.create", parts={"b": "beam", "f": "foot"}, save_as="rig")
    rig = ws.load("rig")
    assert {i.id: i.targets for i in rig.intents} == {
        "long": ("b/box.side[-x]", "b/box.side[+x]"),
        "wall": ("b/box.top",),
    }
    assert rig.tags == {"mount": "b/box.top"}
    rows = _rows(call("check.intent", model="rig"))
    assert (rows["long"]["status"], rows["long"]["value"]) == ("pass", pytest.approx(40))
    assert (rows["wall"]["status"], rows["wall"]["value"]) == ("fail", pytest.approx(10, rel=1e-3))  # negative control
