"""model.intent: add a typed design-intent record to a model (section 4.10.1); check.intent checks it later."""

from __future__ import annotations

import contextlib
import dataclasses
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


def _own_call(ctx: Ctx, ref: Any, loaded: Any, params: dict[str, Any]) -> dict[str, Any]:
    """The params of an assert whose params.with speaks of the model as "this model": a selector with the model's own name
    in front would go on measuring that name, whatever version of the part is checked, and nothing could keep it on
    its face. A pinned version of it (lid@v3) beside its bare name is the earlier version to compare with. A word that
    names no model in the workspace, but a tag, a line or a part of this one, means that. Picks by a place are stored as
    targets are (E_REF_NOT_FOUND: a selector that selects nothing)."""
    from cad_for_ai.core.refs import split_model
    from cad_for_ai.kernel.follow import stored_target
    from cad_for_ai.kernel.intents import map_call, qualifiers

    call = params.get("with")
    if not isinstance(call, dict) or not isinstance(params.get("op"), str):
        return params

    def saved(name: Any) -> Any:
        """The version a model ref means now; None when there is none."""
        with contextlib.suppress(CadError, NotImplementedError):
            return ctx.workspace.resolve(name) if isinstance(name, str) else None
        return None

    def equal(name: Any) -> bool:
        found, own = saved(name), saved(ref)
        if name is None or name == ref or found is None or found.hash != loaded.version_hash():
            return name is not None and name == ref
        # an equal copy under a name of its own is another model: the two are there to be compared
        return own is None or None in (own.name, found.name) or own.name == found.name

    names: set[str] = set()  # how the call names this model

    def named(what: str, path: str, value: Any) -> Any:
        front = split_model(value)[0] or value if what in ("other", "text", "model") else None
        names.update([front] if front is not None and equal(front) else [])
        return value

    def this(name: Any) -> bool:
        return equal(name) and (len(names) < 2 or not isinstance(name, str) or "@" not in name)

    def meant(word: str) -> str | None:
        """What a word without a model of that name selects here."""
        with contextlib.suppress(CadError, NotImplementedError):
            ctx.entities(f"({word})", loaded)
            return f"({word})"
        return f"{word}/all" if loaded.kind == "asm" and word in loaded.parts else None

    def change(what: str, path: str, value: Any) -> Any:
        if what == "model":
            return "(all)" if this(value) else value
        name, rest, _ = split_model(value) if what in ("other", "text") else (None, value, 0)
        if name is not None and this(name):
            value = rest
        elif what == "text":
            with contextlib.suppress(CadError):  # a free-form value: most are no selectors
                return stored_target(loaded, value)
            return value
        elif what == "other":
            here = "all" if this(value) else meant(value) if name is None and saved(value) is None else None
            if here is None:
                return value  # it speaks of another model
            value = here
        elif what != "entity":
            return value
        try:
            ctx.entities(value, loaded)
        except CadError as err:
            raise CadError(err.code, f"params.with.{path}: {err.msg}", err.fix, param="params") from err
        return stored_target(loaded, value)

    call = {k: v for k, v in call.items() if not (k in ("model", "asm") and this(v))}
    map_call(params["op"], call, named, qualifiers(loaded))
    return {**params, "with": map_call(params["op"], call, change, qualifiers(loaded))}


def _target(model: Any, target: str) -> str:
    """A bare part name of an assembly is the whole part, "<part>/all" (intent targets are selectors)."""
    parts = getattr(model, "parts", None) if getattr(model, "kind", None) == "asm" else None
    return f"{target}/all" if parts and target in parts else target


def _own(ctx: Ctx, ref: Any, model: Any, target: str) -> str:
    """The target without the name of the model in front. Who names another part may want a requirement between the two:
    then the refusal says that an assembly is the place for it."""
    from cad_for_ai.core.refs import split_model

    try:
        return ctx.selector(target, model)
    except CadError as err:
        other = str(split_model(target)[0]).partition("@")[0]
        if err.code == "E_PARAM_CONFLICT" and model.kind != "asm" and other != str(ref).partition("@")[0]:
            err.fix = f"for two parts make an assembly (asm.create) and name <part>/<selector>, or {err.fix}"
        raise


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
    errors=("E_PARAM_MISSING", "E_PARAM_CONFLICT", "E_PARAM_RANGE", "E_REF_NOT_FOUND", "E_EXPR_INVALID"),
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
        Targets stay on the entities they select now, as tags do (model.tag), and directions in params (force_n,
        pull, direction, plane) turn with the part. So do the selectors, directions and points in params.with of an
        assert; write them without a model: the one that is checked is meant. A filter such as faces(type=cyl) also
        takes in faces that are added later, for kinds that look at every face (min_wall, no_seam, ...) and for the
        region or select of an assert; else W_INTENT_PARTIAL names them. A dimension without nominal_mm stores the
        value measured now. Intents are never replaced.
    """
    from cad_for_ai.kernel.follow import stored_target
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
    if kind == "assert":
        values = _own_call(ctx, model, loaded, values)
    record = Intent(
        id=iid,
        kind=kind,
        targets=tuple(_target(loaded, _own(ctx, model, loaded, str(t))) for t in targets),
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
    from cad_for_ai.lib.intent.compile import check_metrics, missing_params

    lacking = missing_params(kind, values)
    if lacking:
        raise CadError(
            "E_PARAM_MISSING",
            f"{kind} intents need params.{lacking[0]}" + (f" and {len(lacking) - 1} more" if len(lacking) > 1 else ""),
            f"pass params with {', '.join(lacking)} (kind {kind} takes {', '.join(sorted(info.params))})",
            param="params",
            allowed=sorted(info.params),
        )
    if kind == "assert":
        try:
            check_metrics(str(values["op"]), values["assert"])
        except CadError as err:
            err.param = "params"
            raise
    for target in record.targets:
        ctx.entities(target, loaded)  # E_REF_NOT_FOUND / E_REF_SYNTAX naming the target
    record = dataclasses.replace(record, targets=tuple(stored_target(loaded, t) for t in record.targets))
    data: dict[str, Any] = {"intent_id": iid}
    if kind == "dimension" and values.get("nominal_mm") is None:
        nominal = _measure_nominal(ctx, model, record.targets, values)
        if nominal is not None:
            record = dataclasses.replace(record, params={**values, "nominal_mm": nominal})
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
