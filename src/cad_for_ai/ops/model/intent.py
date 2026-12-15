"""model.intent: add a typed design-intent record to a model (section 4.10.1); check.intent checks it later."""

from __future__ import annotations

import re
from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef

_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def _convert_params(kind_params: dict[str, str], params: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Params with unit strings converted to each parameter's unit ("0.35 mm", "2 kN"); notes for meta."""
    from cad_for_ai.core.units import convert, registered_unit

    out: dict[str, Any] = {}
    notes: list[str] = []
    for key, value in params.items():
        unit = kind_params.get(key)
        if unit and registered_unit(unit) is not None:
            if isinstance(value, str):
                number, note = convert(value, unit)
                out[key] = number
                if note:
                    notes.append(f"params.{key}: {note}")
                continue
            if isinstance(value, list):
                converted = []
                for item in value:
                    converted.append(convert(item, unit)[0] if isinstance(item, (str, int, float)) else item)
                out[key] = converted
                continue
        out[key] = value
    return out, notes


def _target(model: Any, target: str) -> str:
    """A bare part name of an assembly is the whole part, "<part>/all" (intent targets are selectors)."""
    parts = getattr(model, "parts", None) if getattr(model, "kind", None) == "asm" else None
    return f"{target}/all" if parts and target in parts else target


@op(
    "model.intent",
    version="1.0.0",
    produces="brep",
    returns={
        "intent_id": Metric("str", "id of the added intent", priority=0),
        "intents": Metric("count", "intents on the model now"),
        "nominal_mm": Metric("mm", "dimension intents without nominal_mm: the value measured now and stored"),
        "converted": Metric("str", "unit strings of params converted: params.<key>: <text> -> <value>", shape="list"),
    },
    cost="fast",
    stability="stable",
    errors=("E_PARAM_MISSING", "E_PARAM_CONFLICT", "E_PARAM_RANGE", "E_REF_NOT_FOUND"),
    keywords=("intent", "requirement", "design intent", "clearance", "load", "min wall", "solid zone", "spec"),
    validated_by=(
        "tests/ops/model/test_intent.py::test_required_params",
        "tests/ops/model/test_intent.py::test_errors",
        "tests/ops/model/test_intent.py::test_clearance_intent_on_two_boxes",
        "tests/ops/model/test_intent.py::test_unit_strings_and_default_ids",
        "tests/ops/model/test_intent.py::test_intent_survives_a_later_op",
    ),
    examples=[
        Example(
            {
                "model": "fixture:two_boxes",
                "kind": "clearance",
                "targets": ["box_a.top", "box_b.top"],
                "params": {"min_gap_mm": 0.3},
            },
            expect={"intents": (1, 0.0)},
        ),
        Example(
            {
                "model": "fixture:two_boxes",
                "kind": "dimension",
                "targets": ["box_a.side[-x]", "box_b.side[+x]"],
                "params": {"plus_mm": "0.02 cm"},
            },
            expect={"nominal_mm": (20.5, 1e-6)},
            note="measure the outside span and store a positive tolerance of 0.2 mm",
        ),
    ],
)
def intent(
    ctx: Ctx,
    model: ModelRef,
    kind: str,
    targets: list[str],
    params: dict = {},  # noqa: B006 - the documented signature; never mutated
    id: str | None = None,
    why: str = "",
    near_policy: Literal["warn", "fail"] | None = None,
) -> Result:
    """Add a typed design intent (clearance, load, min_wall, ...) to a model.

    Args:
        model: the model.
        kind: an intent kind (docs page: targets, params).
        targets: selectors on the model (lid/<sel> on assemblies).
        params: the kind's params, e.g. {"min_gap_mm": 0.35}.
        id: the intent id; default <kind>_<n>.
        why: the reason, echoed by check.intent.
        near_policy: warn or fail inside the accuracy band.

    Notes:
        A dimension without nominal_mm stores the value measured now. Intents are never replaced.
    """
    from cad_for_ai.kernel.model import Intent, check_intent, intent_kind

    info = intent_kind(kind)
    loaded = ctx.load(model)
    existing = {i.id for i in loaded.intents}
    if id is None:
        n = 1 + sum(1 for i in loaded.intents if re.fullmatch(rf"{re.escape(kind)}_\d+", i.id))
        iid = f"{kind}_{n}"
        while iid in existing:
            n += 1
            iid = f"{kind}_{n}"
    else:
        if not _ID_RE.match(id):
            raise CadError(
                "E_PARAM_TYPE", f"intent id {id!r} must match [a-z][a-z0-9_]{{0,63}}", "rename it", param="id"
            )
        if id in existing:
            k = 2
            while f"{id}_{k}" in existing:
                k += 1
            raise CadError(
                "E_PARAM_CONFLICT",
                f"the model already has an intent {id!r}",
                "intents are carried and never replaced: pass another id, or add it to an earlier version",
                param="id",
                retry={"id": f"{id}_{k}"},
            )
        iid = id
    values, notes = _convert_params(dict(info.params), dict(params))
    record = Intent(
        id=iid,
        kind=kind,
        targets=tuple(_target(loaded, str(t)) for t in targets),
        params=values,
        why=why,
        source="agent",
        near_policy=near_policy,
    )
    problems = check_intent(record)
    if problems:
        raise CadError(
            "E_PARAM_RANGE",
            "; ".join(problems),
            f"fix the intent (kind {kind} takes {info.targets} targets and params {', '.join(sorted(info.params))})",
            param="params" if "params" in " ".join(problems) else "targets",
        )
    from cad_for_ai.lib.intent.compile import missing_params

    lacking = missing_params(kind, values)
    if lacking:
        raise CadError(
            "E_PARAM_MISSING",
            f"{kind} intents need params.{lacking[0]}" + (f" and {len(lacking) - 1} more" if len(lacking) > 1 else ""),
            f"pass params with {', '.join(lacking)} (kind {kind} takes {', '.join(sorted(info.params))})",
            param="params",
            allowed=sorted(info.params),
        )
    for target in record.targets:
        ctx.entities(target, loaded)  # E_REF_NOT_FOUND / E_REF_SYNTAX naming the target
    data: dict[str, Any] = {"intent_id": iid}
    if kind == "dimension" and values.get("nominal_mm") is None:
        nominal = _measure_nominal(ctx, model, record.targets, values)
        if nominal is not None:
            record = Intent(
                id=record.id,
                kind=record.kind,
                targets=record.targets,
                params={**values, "nominal_mm": nominal},
                why=record.why,
                source=record.source,
                near_policy=record.near_policy,
            )
            data["nominal_mm"] = nominal
    out = loaded.evolve(intents=(*tuple(loaded.intents), record))
    data["intents"] = len(out.intents)
    if notes:
        data["converted"] = notes
    where = f" on {', '.join(record.targets)[:60]}" if record.targets else ""
    measured = f", nominal measured {data['nominal_mm']:.6g} mm" if "nominal_mm" in data else ""
    return Result(
        data=data,
        models={"out": out},
        summary=f"intent {iid} ({kind}{where}{measured}); {len(out.intents)} intents",
    )


def _measure_nominal(ctx: Ctx, model: Any, targets: tuple[str, ...], params: dict[str, Any]) -> float | None:
    """The dimension's value now (section 4.10.1: nominal_mm is measured when omitted): measure.distance between
    two targets, else measure.radius of one (diameter unless measure is radius). None when the model is not a ref
    the measuring op can read, or the measurement fails (check.intent then reports the intent as measured)."""
    from cad_for_ai.lib.intent.compile import pinned_ref

    ref = pinned_ref(ctx, model)
    if ref is None or not targets:
        return None
    try:
        if len(targets) >= 2:
            res = ctx.call("measure.distance", a=f"{ref}::{targets[0]}", b=f"{ref}::{targets[1]}")
            value = res.data.get("distance_mm")
        else:
            res = ctx.call("measure.radius", entity=f"{ref}::{targets[0]}")
            key = "radius_mm" if str(params.get("measure") or "diameter") == "radius" else "diameter_mm"
            value = res.data.get(key)
    except CadError:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return round(float(value), 6)
