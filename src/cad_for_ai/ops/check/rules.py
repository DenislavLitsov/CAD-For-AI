"""check.rules: run a rule pack (a shop's or print farm's limits as data, section 7.5) against a model."""

from __future__ import annotations

import json
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import ModelRef, ProfileRef
from cad_for_ai.pipeline import schema as _schema  # noqa: F401 - registers rules-1 (packs are validated on load)


def _model_param(op_name: str) -> str:
    """The parameter a rule's op takes the model in: model, else target (check.laser)."""
    from cad_for_ai.core.registry import active

    props = (active().get(op_name).params_schema or {}).get("properties") or {}
    if "model" in props or not props:
        return "model"
    if "target" in props:
        return "target"
    raise CadError(
        "E_PARAM_RANGE",
        f"rule op {op_name} takes no model or target parameter",
        "rule packs run ops that check a model",
        param="pack",
    )


def _profile_param(op_name: str, profile: str) -> str | None:
    """The parameter named after the profile's kind (printer, machine, molding, sheet, cut2d, material), if the op
    declares it."""
    from cad_for_ai.core.registry import active

    kind = profile.split(":", 1)[0]
    schema = active().get(op_name).params_schema or {}
    props = schema.get("properties") or {}
    if not props and schema.get("additionalProperties", False):
        return kind  # an op that takes any parameter (a stub) gets it under the kind's name
    return kind if kind in props else None


@op(
    "check.rules",
    version="1.0.0",
    returns={
        "rules": Metric("table", "per rule: id status value limit", shape="table", priority=0),
        "failed": Metric("count", "rules that fail", priority=0),
    },
    cost="slow",
    stability="stable",
    errors=("E_REF_NOT_FOUND", "E_SCHEMA_INVALID", "E_EXPR_INVALID", "E_PARAM_RANGE"),
    keywords=("rule pack", "design rules", "shop limits", "dfm", "manufacturability", "checklist"),
    validated_by=(
        "tests/ops/check/test_rules.py::test_pack_rules_pass_and_fail",
        "tests/ops/check/test_rules.py::test_rule_ops_run_once_with_profile",
        "tests/ops/check/test_rules.py::test_unknown_pack",
    ),
    examples=[
        Example(
            {"model": "fixture:cube", "pack": "fdm.basic"},
            expect={"failed": (0, 0)},
            note="the generic FDM rules on a 10 mm cube standing on the bed: every rule passes",
        )
    ],
)
def rules(ctx: Ctx, model: ModelRef, pack: str, profile: ProfileRef | None = None) -> Result:
    """Run a rule pack (data/rules/<pack>.json) against a model: one check per rule.

    Args:
        model: the model to check.
        pack: the rule pack name, e.g. fdm.basic or cnc.shop_basic (workspace cadforai_profiles/rules/ first).
        profile: a profile passed to each rule's op under its kind's name (printer, machine, molding, ...).

    Notes:
        A pack is {"rules": name, "version", "checks": [{"id", "op", "with", "assert", "sev", "why"}]}; each op
        runs once per distinct with; inside the op's accuracy band a rule is near (warn). An assertion naming a
        metric its op does not return is E_EXPR_INVALID; an op or a limit that cannot be evaluated fails with its
        error code as value.
    """
    from cad_for_ai.core.check_files import APART
    from cad_for_ai.core.registry import active
    from cad_for_ai.core.result import check_status
    from cad_for_ai.lib.intent.compile import judge, unknown_names, worst_status

    doc = ctx.data("rules", pack)
    entries = list(doc.get("checks") or []) if isinstance(doc, dict) else []
    if not entries:
        raise CadError("E_SCHEMA_INVALID", f"rule pack {pack} has no checks", "add checks to the pack", param="pack")
    for rule in entries:  # a misspelt metric is a bug of the pack: say so before anything runs
        try:
            returns = [str(k) for k in (active().get(str(rule["op"])).returns or {})]
        except CadError:
            continue  # the op's own error is reported as the rule's result
        for src in rule["assert"] if isinstance(rule["assert"], list) else [rule["assert"]]:
            bad = unknown_names(str(src), returns)
            if bad:
                name, close = bad[0]
                raise CadError(
                    "E_EXPR_INVALID",
                    f"rule pack {pack}, rule {rule['id']}: {rule['op']} returns no {name!r} ({src!r})",
                    "fix the rule's assertion in the pack (cadforai describe <op> lists its returns)",
                    param="pack",
                    did_you_mean=close,
                )
    results: dict[str, Any] = {}
    errors: dict[str, CadError] = {}
    checks: list[Check] = []
    rows: list[list[Any]] = []
    for rule in entries:
        op_name = str(rule["op"])
        params = dict(rule.get("with") or {})
        params[_model_param(op_name)] = model
        if profile:
            name = _profile_param(op_name, profile)
            if name is not None:
                params[name] = profile
        key = op_name + json.dumps(params, sort_keys=True, default=str)
        if key not in results and key not in errors:
            try:
                results[key] = ctx.call(op_name, **params)
            except CadError as err:
                errors[key] = err
        rid = f"rules.{rule['id']}"
        sev = "warn" if str(rule.get("sev") or "fail") == "warn" else "fail"
        why = str(rule.get("why") or "") or None
        if key in errors:
            err = errors[key]
            apart = err.code == APART  # nothing was judged, which is no warning
            sev = "fail" if apart else sev
            check = Check(rid, value=err.code, limit="ok", cmp="==", sev=sev, why=f"{op_name}: {err.msg}"[:200])  # type: ignore[arg-type]
            check.status, check.margin = check_status(check)
            checks.append(check)
            rows.append([rule["id"], "error" if apart else check.status, err.code, "ok"])
            continue
        result = results[key]
        srcs = rule["assert"] if isinstance(rule["assert"], list) else [rule["assert"]]
        outcomes, _ = judge(srcs, result, accuracy=result.accuracy, sev=sev)
        status = worst_status([o.status for o in outcomes])
        worst = next(o for o in outcomes if o.status == status)
        numeric = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (worst.value, worst.limit))
        if worst.cmp is not None and numeric:
            check = Check(
                rid,
                value=worst.value,
                limit=worst.limit,
                cmp=worst.cmp,  # type: ignore[arg-type]
                unit=worst.unit,
                sev=sev,  # type: ignore[arg-type]
                why=why,
            )
            from cad_for_ai.core.result import check_tol

            check.tol = check_tol(check, result.accuracy) if check.unit else None
        else:
            value, limit = worst.shown()
            check = Check(rid, value=value, limit=limit, cmp="==", sev=sev, why=worst.error or why)  # type: ignore[arg-type]
        if worst.error:  # not judged (no such metric, a step that has not run): a failed rule whatever its sev
            check.sev = "fail"
        check.status, check.margin = status, worst.margin  # type: ignore[assignment]
        checks.append(check)
        rows.append([rule["id"], status, check.value, check.limit])
    failed = sum(1 for c in checks if c.status == "fail")
    return Result(
        data={"rules": {"cols": ["id", "status", "value", "limit"], "rows": rows}, "failed": failed},
        checks=checks,
        method="analytic",
    )
