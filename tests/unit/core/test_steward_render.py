"""Rendering issues fixed by the core steward: the models map is shortened within the budget
(fix-mesh/models-map-not-truncated) and an input warning the op resolved leaves no marker in the summary
(fix-mesh/not-solid-input-marker)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.render import DEFAULT_BUDGET_TOKENS, dumps, estimate_tokens, render_dict
from cad_for_ai.core.types import MeshIn

R = {"watertight": Metric("bool", "closed")}


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def test_a_long_models_map_is_shortened() -> None:
    """121 model roles (mesh.bodies split) are about 935 tokens: the map keeps 12 roles, "out" first, and truncated
    names it with [shown, total], so the envelope fits the default budget of 600 tokens (9.6)."""
    full = {
        "ok": True,
        "op": "mesh.bodiesfake@1.0.0",
        "id": "r:12345678",
        "summary": "split 120 bodies",
        "data": {"bodies": 120},
        "models": {**{f"body{i}": f"part-body{i}@v1" for i in range(120)}, "out": "part@v2"},
        "metrics": {"bodies": {"unit": "count"}},
        "meta": {"v": 1},
    }
    env = render_dict(full)
    assert next(iter(env["models"])) == "out" and len(env["models"]) == 12
    assert env["truncated"] == {"models": [12, 121]}
    assert estimate_tokens(dumps(env)) <= DEFAULT_BUDGET_TOKENS
    assert len(render_dict(full, detail="full")["models"]) == 121


def test_a_resolved_input_warning_leaves_the_summary(reg: Registry) -> None:
    """An op that closes an open input says so (Ctx.resolve_warning): the input's W_NOT_SOLID stays in warn with
    "(resolved: ...)" but is no longer trust-critical, so the summary carries no "not a closed solid" marker and
    detail=summary does not list the code."""
    from cad_for_ai import call

    @op("mesh.closefake", version="1.0.0", returns=R)
    def closefake(ctx: Ctx, model: MeshIn) -> dict:
        """Close the input.

        Args:
            model: the mesh.
        """
        ctx.warn("W_NOT_SOLID", "scan.stl is not a closed solid")  # as a reader warns while loading
        ctx.resolve_warning("W_NOT_SOLID", "the holes were closed")
        return {"watertight": True}

    env = call("mesh.closefake", model="fixture:cube")
    assert env.ok and "not a closed solid)" not in env.summary
    shown = env.to_dict()
    assert shown["warn"] == [
        {"code": "W_NOT_SOLID", "msg": "scan.stl is not a closed solid (resolved: the holes were closed)"}
    ]
    assert "warn" not in env.to_dict(detail="summary")
