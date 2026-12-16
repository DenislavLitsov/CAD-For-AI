"""model.history: the stored versions of a workspace model, oldest first (section 8.9)."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef


@op(
    "model.history",
    version="1.0.0",
    returns={
        "versions": Metric(
            "table", "v, hash (8 hex), kind, op, result, time (whole s since 1970, UTC)", "table", volatile=True
        ),
    },
    cost="instant",
    stability="stable",
    cacheable=False,
    keywords=("versions", "undo", "previous version", "changes", "who made", "timeline"),
    validated_by=(
        "tests/ops/model/test_history.py::test_versions_in_order",
        "tests/ops/model/test_history.py::test_fixtures_and_files_have_none",
        "tests/ops/model/test_history.py::test_times_are_whole_seconds",
    ),
    examples=[
        Example(
            {"model": "post"},
            setup=(
                {"op": "mesh.primitive", "params": {"shape": "box", "size_mm": [10, 10, 20], "save_as": "post"}},
                {"op": "mesh.primitive", "params": {"shape": "box", "size_mm": [10, 10, 25], "save_as": "post"}},
            ),
            expect={"versions[0].v": (1, 0), "versions[1].v": (2, 0), "versions[1].kind": ("mesh", 0)},
            note="Use a fresh project. The second height creates a revision of the same model.",
        )
    ],
)
def history(ctx: Ctx, model: ModelRef) -> Result:
    """The stored versions of a workspace model, oldest first: version, hash, kind, op, result.

    Args:
        model: a workspace model name (any version of it: the whole history is listed); fixtures and files
            have no stored versions.

    Notes:
        Refs to a version: name@vN or name@<hash8>; result is the r:ID of the call that saved it (cadforai show).
    """
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.refs import parse_model_ref

    name = None
    pinned = False
    if isinstance(model, str):
        parsed = parse_model_ref(model)
        if parsed.kind == "name":
            name = parsed.value
            pinned = parsed.version not in (None, "latest")
        elif parsed.kind == "result":
            try:
                name = ctx.workspace.resolve(model).name
                pinned = True
            except (NotImplementedError, CadError):
                name = None
    entries: list[dict[str, Any]] = []
    if name is None:
        ctx.load(model)  # a fixture or file has no stored versions, but an unknown one is E_REF_NOT_FOUND
    else:
        try:
            # Pinned refs still identify the same stored history in Trash.
            entries = list(ctx.workspace.names(include_trashed=pinned).get(name) or [])
        except NotImplementedError:
            entries = []
        if not entries and parse_model_ref(str(model)).kind == "name":
            ctx.load(model)  # raises E_REF_NOT_FOUND with near misses for unknown names
    # whole seconds: the renderer keeps 4 significant digits of a float without a unit suffix, which made every
    # version show the same time; an int is written exactly
    rows = [
        [e.get("v"), str(e.get("hash", ""))[:8], e.get("kind"), e.get("op"), e.get("result"), _seconds(e.get("time"))]
        for e in entries
    ]
    data = {"versions": {"cols": ["v", "hash", "kind", "op", "result", "time"], "rows": rows}}
    if rows:
        last = rows[-1]
        text = f"{name}: {len(rows)} version{'s' if len(rows) != 1 else ''}, latest v{last[0]} by {last[3]}"
    else:
        text = f"{model if isinstance(model, str) else 'the model'} has no stored versions"
    return Result(data=data, summary=text)


def _seconds(value: Any) -> int | None:
    """A stored save time as whole seconds since 1970 (None when absent or not a number)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return round(float(value))
