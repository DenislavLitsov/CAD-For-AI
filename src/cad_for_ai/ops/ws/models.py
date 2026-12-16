"""ws.models: the stored model versions of the workspace as a table."""

from __future__ import annotations

import difflib

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result

_COLS = ("name", "v", "kind", "hash", "op", "time")


@op(
    "ws.models",
    version="1.0.0",
    returns={
        "rows": Metric(
            "table", "name, v, kind, hash (8 hex), op, time (unix s) of each version", shape="table", volatile=True
        ),
        "names": Metric("count", "distinct model names listed", priority=0),
        "versions": Metric("count", "versions listed", priority=0),
    },
    cost="instant",
    cacheable=False,
    stability="stable",
    errors=("E_PARAM_RANGE",),
    keywords=("models", "versions", "history", "list", "saved", "names", "workspace"),
    validated_by=("tests/ops/ws/test_models.py::test_models_lists_versions_in_order",),
    examples=[
        Example(
            {"name": "block"},
            setup=(
                {"op": "mesh.primitive", "params": {"shape": "box", "size_mm": [10, 20, 30], "save_as": "block"}},
                {"op": "mesh.primitive", "params": {"shape": "box", "size_mm": [10, 20, 35], "save_as": "block"}},
            ),
            expect={"names": (1, 0), "versions": (2, 0)},
            note="Two different heights under one name in a new project.",
        )
    ],
)
def models(ctx: Ctx, name: str | None = None, kind: str | None = None) -> Result:
    """List the stored model versions, optionally of one name or model kind.

    Args:
        name: only this model name.
        kind: only this model kind (mesh, brep, sketch, flat, asm, ...).

    Notes:
        Sorted by name and version; hash is the first 8 hex digits of the content address (name@<hash8>).
    """
    if kind is not None:
        _check_kind(ctx, kind)
    rows = ctx.workspace.models(name, kind)
    table = [
        [r.get("name"), r.get("v"), r.get("kind"), str(r.get("hash") or "")[:8], r.get("op"), _seconds(r.get("time"))]
        for r in rows
    ]
    names = len({r[0] for r in table})
    summary = f"{len(table)} versions of {names} models"
    if name or kind:
        summary += (
            " (" + ", ".join(x for x in (f"name {name}" if name else "", f"kind {kind}" if kind else "") if x) + ")"
        )
    return Result(
        data={"rows": {"cols": list(_COLS), "rows": table}, "names": names, "versions": len(table)},
        summary=summary,
        method="workspace",
    )


def _seconds(value: object) -> int | None:
    """A unix time as whole seconds (integers render exactly; floats would keep 4 significant digits)."""
    return round(float(value)) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _check_kind(ctx: Ctx, kind: str) -> None:
    """E_PARAM_RANGE unless `kind` is a model kind: a built-in or registered kind, or one stored in the workspace."""
    from cad_for_ai.core.op import BUILTIN_MODEL_KINDS
    from cad_for_ai.kernel.model import MODEL_KINDS

    stored = {str(e.get("kind")) for entries in ctx.workspace.names().values() for e in entries if e.get("kind")}
    known = sorted(set(BUILTIN_MODEL_KINDS) | set(MODEL_KINDS) | stored)
    if kind not in known:
        raise CadError(
            "E_PARAM_RANGE",
            f"{kind!r} is not a model kind",
            "pass one of allowed (a model kind, not a file format)",
            param="kind",
            allowed=known,
            did_you_mean=difflib.get_close_matches(kind, known, n=3, cutoff=0.6),
        )
