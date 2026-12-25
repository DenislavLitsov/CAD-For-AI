"""report.card: run every applicable check group of a model in parallel and give one verdict."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import AsmIn, ModelRef, ProfileRef, ToolpathIn


def _min_wall(ctx: Ctx, process: str, profile: str | None) -> float | None:
    """min_wall_mm of the profile (given, else the process default), None when there is none."""
    from cad_for_ai.lib.intent.card import DEFAULT_PROFILES

    ref = profile or DEFAULT_PROFILES.get(process)
    if not ref:
        return None
    try:
        value = ctx.profile(ref)["min_wall_mm"]
    except (CadError, KeyError, TypeError):
        return None
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _part_ref(asm: Any, name: str) -> Any:
    """A part of an assembly as a model ref ("lid@v3", its source), else the attached part model itself."""
    part = asm.parts[name]
    source = str(getattr(part, "source", "") or "")
    if source:
        return source
    return asm.part_model(name)


def _resolvable(op_name: str) -> str | None:
    """None when the op can be looked up here, else the error code (E_OP_UNKNOWN, ...). Run serially before the
    groups fan out: the first lookup imports the op's module, and parallel first lookups race in the core registry
    (core issue fix-pipeline/FP-1)."""
    from cad_for_ai.core.registry import active

    try:
        active().get(op_name)
    except CadError as err:
        return err.code
    return None


def _cut(text: str, limit: int = 100) -> str:
    """`text` within `limit` characters, cut at a word boundary."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 3]
    space = cut.rfind(" ")
    return (cut[:space] if space > limit // 2 else cut).rstrip(" ,;:") + "..."


def _last_toolpath(ctx: Ctx, model_ref: Any, gcode: str | None) -> str | None:
    """The toolpath of the previous slice of this model from the workspace's slices index, when it names one."""
    if not isinstance(model_ref, str) or gcode is None:
        return None
    name = model_ref.split("@", 1)[0].split("::", 1)[0]
    try:
        items = ctx.index("slices").items()
    except Exception:  # noqa: BLE001 - no index (or no workspace): no comparison
        return None
    best: tuple[float, str] | None = None
    for _key, value in items:
        if not isinstance(value, dict):
            continue
        toolpath = value.get("toolpath")
        model = str(value.get("model") or "").split("@", 1)[0]
        if not isinstance(toolpath, str) or toolpath == gcode or model != name:
            continue
        stamp = float(value.get("time") or 0.0)
        if best is None or stamp > best[0]:
            best = (stamp, toolpath)
    return best[1] if best is not None else None


@op(
    "report.card",
    version="1.0.0",
    returns={
        "groups": Metric("table", "per group call: group op verdict summary", shape="table", priority=0),
        "incomplete": Metric("table", "missing evidence: missing op (the op that supplies it)", shape="table"),
        "checks_run": Metric("count", "op calls the card ran"),
    },
    cost="heavy",
    runs_in="main",
    cacheable=False,
    stability="stable",
    errors=("E_PARAM_RANGE", "E_REF_NOT_FOUND"),
    keywords=(
        "report card",
        "all checks",
        "readiness",
        "manufacturability",
        "review",
        "summary",
        "verdict",
        "sign-off",
        "missing evidence",
    ),
    validated_by=(
        "tests/ops/report/test_card.py::test_missing_op",
        "tests/ops/report/test_card.py::test_walls_near",
        "tests/ops/report/test_card.py::test_fdm_without_gcode_lists_slice_run",
        "tests/ops/report/test_card.py::test_failing_check_fdm_fails_the_card",
        "tests/ops/report/test_card.py::test_groups_run_in_parallel",
        "tests/ops/report/test_card.py::test_motion_slice_strength_and_regressions",
    ),
    examples=[
        Example(
            {"model": "fixture:cube", "process": "fdm"},
            expect={"checks_run": (4, 0), "groups[0].verdict": ("pass", 0), "incomplete[0].op": ("slice.run", 0)},
            note="In a fresh project the solid passes but the report lacks toolpath and intent evidence.",
        )
    ],
)
def card(
    ctx: Ctx,
    model: ModelRef,
    process: Literal["fdm", "sla", "sls", "cnc", "molding", "sheet", "laser"] = "fdm",
    asm: AsmIn | None = None,
    gcode: ToolpathIn | None = None,
    run_fe: bool = False,
    profile: ProfileRef | None = None,
) -> Result:
    """Run every applicable check of a model in parallel: one verdict, missing evidence named.

    Args:
        model: the part or assembly.
        process: whose check.<process> runs.
        asm: an assembly holding the model.
        gcode: the printed toolpath.
        run_fe: run FE for load intents.
        profile: its min_wall_mm sets the walls limit.

    Notes:
        Missing evidence, an op not installed or an unchecked intent is an incomplete row naming its op.
    """
    from cad_for_ai.lib.intent.card import MISSING_CODES, Missing, card_verdict, group_verdict, plan_card
    from cad_for_ai.lib.intent.compile import least_exact, pinned_ref
    from cad_for_ai.pipeline.calls import available_workers, call_op, run_parallel
    from cad_for_ai.pipeline.regress import DEFAULT_FILE, default_files

    loaded = ctx.load(model)
    ref = pinned_ref(ctx, model)
    model_arg: Any = ref if ref is not None else loaded
    parts = None
    if getattr(loaded, "kind", None) == "asm":  # part-level groups run on each part's own model
        parts = {str(name): _part_ref(loaded, str(name)) for name in sorted(getattr(loaded, "parts", {}) or {})}
    asm_ref = pinned_ref(ctx, asm) if asm is not None else None
    asm_model = ctx.load(asm, "asm") if asm is not None else None
    # check.regress(file=default) runs every default file; a card that is a case itself does not run the cases again
    checks_file = DEFAULT_FILE if not ctx.inside("check.regress") and default_files(ctx.workspace) else None
    plan = plan_card(
        model=loaded,
        model_ref=model_arg,
        process=process,
        asm_ref=asm_ref,
        asm=asm_model,
        gcode=gcode,
        run_fe=run_fe,
        profile=profile,
        min_wall_mm=_min_wall(ctx, process, profile),
        checks_file=checks_file,
        last_toolpath=_last_toolpath(ctx, ref, gcode),
        parts=parts,
    )
    missing = list(plan.missing)
    looked_up = {name: _resolvable(name) for name in sorted({c.op for c in plan.calls})}
    unavailable = {name: code for name, code in looked_up.items() if code in MISSING_CODES}  # else: its envelope
    runnable = [c for c in plan.calls if c.op not in unavailable]
    envelopes = dict(
        zip(
            map(id, runnable),
            run_parallel(ctx, lambda c: call_op(ctx, c.op, c.params), runnable, available_workers(ctx)),
        )
    )
    rows: list[list[Any]] = []
    verdicts: list[str] = []
    methods: list[str] = []
    intent_env = None
    warned: set[tuple[str, str]] = set()
    for c in plan.calls:
        env = envelopes.get(id(c))
        if env is None:  # the op cannot be looked up here: no evidence, not a failure
            code = unavailable[c.op]
            verdict, summary = "incomplete", f"{code}: {c.op} is not available here"
            if not any(m.op == c.op for m in missing):
                missing.append(Missing(c.group, f"{c.group} check ({code})", c.op))
        else:
            full = env.full or {}
            data = full.get("data") or {}
            code = env.error.code if env.error is not None else None
            verdict = group_verdict(
                env.ok,
                env.verdict,
                code=code,
                min_mm=data.get("min_mm"),
                min_wall_mm=c.min_wall_mm,
                accuracy=full.get("accuracy") or {},
            )
            if env.ok:
                summary = str(env.summary or "")
                if c.min_wall_mm is not None:
                    summary = f"vs {c.min_wall_mm} mm: " + summary
                if full.get("method"):
                    methods.append(str(full["method"]))
            else:
                err = env.error
                summary = f"{err.code}: {err.msg}" if err is not None else "failed"
                if code in MISSING_CODES and not any(m.op == c.op for m in missing):
                    missing.append(Missing(c.group, f"{c.group} check ({code})", c.op))
            for w in full.get("warn") or ():
                _forward(ctx, w, c.group, warned)
        if c.part is not None:
            summary = f"{c.part}: {summary}"
        rows.append([c.group, c.op, verdict, _cut(summary)])
        verdicts.append(verdict)
        if c.group == "intent" and env is not None and env.ok:
            intent_env = env.full or {}
    if intent_env is not None:
        missing += _intent_missing(intent_env, missing)
    if plan.strength:
        statuses = []
        table = ((intent_env or {}).get("data") or {}).get("intents") or {}
        for row in table.get("rows", []) if isinstance(table, dict) else []:
            if len(row) >= 3 and row[1] in ("load", "max_deflection"):
                statuses.append(str(row[2]))
        mapping = {"pass": "pass", "near": "warn", "warn": "warn", "fail": "fail", "error": "error"}
        found = [mapping.get(s, "incomplete") for s in statuses] or ["incomplete"]
        order = ("fail", "error", "incomplete", "warn", "pass")
        strength = next(v for v in order if v in found)
        rows.append(["strength", "fe.voxel_static", strength, f"{len(statuses)} load intents (via check.intent)"])
        verdicts.append(strength)
    missing_rows = [[m.missing, m.op] for m in missing]
    verdict = card_verdict(verdicts, missing)
    failing = [r for r in rows if r[2] == "fail"]
    errored = [r for r in rows if r[2] == "error"]
    parts_txt = [f"{len(rows)} checks"]
    if failing:
        parts_txt.append(f"fail: {', '.join(sorted({r[0] for r in failing}))}")
    if errored:
        parts_txt.append(f"error: {', '.join(sorted({r[0] for r in errored}))}")
    if missing:
        parts_txt.append(f"missing: {', '.join(dict.fromkeys(m.op for m in missing))}")
    data: dict[str, Any] = {
        "groups": {"cols": ["group", "op", "verdict", "summary"], "rows": rows},
        "checks_run": len(runnable),
    }
    if missing_rows:
        data["incomplete"] = {"cols": ["missing", "op"], "rows": missing_rows}
    checks = []
    if verdict == "pass":  # a pass shows what it rests on
        checks.append(Check("card.groups_passed", verdicts.count("pass"), len(verdicts), "=="))
    return Result(
        data=data,
        checks=checks,
        verdict=verdict,  # type: ignore[arg-type]
        summary=_cut(f"{verdict.upper()} {'; '.join(parts_txt)}", 160),
        method=least_exact(methods),
    )


def _forward(ctx: Ctx, w: Any, group: str, warned: set[tuple[str, str]]) -> None:
    """Repeat a group's trust-critical warning on the card (once per code and group)."""
    from cad_for_ai.core.errors import code_info

    code = str(w.get("code")) if isinstance(w, dict) else ""
    info = code_info(code) if code else None
    if info is None or not info.critical or w.get("resolved") or (code, group) in warned:
        return
    warned.add((code, group))
    ctx.warn(code, f"{group}: {w.get('msg') or ''}"[:200])


def _intent_missing(intent_env: dict[str, Any], already: list[Any]) -> list[Any]:
    """Incomplete rows for check.intent's missing evidence: each unchecked intent with the op that supplies it, and
    model.intent when the model has no intents."""
    from cad_for_ai.lib.intent.card import Missing

    data = intent_env.get("data") or {}
    table = data.get("intents") or {}
    out: list[Any] = []
    known = {m.op for m in already}
    if not (table.get("rows") if isinstance(table, dict) else None):
        if intent_env.get("verdict") == "incomplete" and "model.intent" not in known:
            out.append(Missing("intent", "design intents of the model", "model.intent"))
        return out
    cols = list(table.get("cols") or [])
    for row in table.get("rows") or []:
        rec = dict(zip(cols, row))
        if rec.get("status") != "unchecked":
            continue
        op_name = str(rec.get("op") or "model.intent")
        if op_name in known and op_name in ("fe.voxel_static", "slice.run", "asm.create"):
            continue  # the card already names this op for the same evidence
        out.append(Missing("intent", f"intent {rec.get('intent')} ({rec.get('kind')})", op_name))
    return out
