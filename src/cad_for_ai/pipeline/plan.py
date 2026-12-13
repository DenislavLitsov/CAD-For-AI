"""Planning (section 5.2, step 2): foreach and matrix expansion, node dependencies, selection by `only` and
`from_step`, and the critical-path priority of every node.

Node ids: `<step>` plainly, `<step>[i]` for foreach item i, `<step>@<k>` for matrix combination k (row-major over
the matrix keys), `<step>[i]@<k>` for both. A node depends on the nodes of its dependency steps within the same
combination (all items of a foreach dependency). Priority = the longest chain of op cost weights from the node to a
sink, so ready nodes go to the pool in critical-path order.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from cad_for_ai.core.errors import CadError
from cad_for_ai.pipeline.spec import Pipeline, Step

__all__ = ["COST_WEIGHTS", "Node", "combinations", "expand", "select"]

COST_WEIGHTS: Mapping[str, float] = {"instant": 1.0, "fast": 2.0, "slow": 10.0, "heavy": 50.0}


@dataclass
class Node:
    """One expanded step."""

    id: str
    step: Step
    k: int | None = None  # matrix combination
    index: int | None = None  # foreach item
    item: dict[str, Any] = field(default_factory=dict)
    vars: dict[str, Any] = field(default_factory=dict)
    combo: dict[str, Any] = field(default_factory=dict)  # the matrix values of its combination
    deps: list[str] = field(default_factory=list)
    priority: float = 0.0

    @property
    def base(self) -> str:
        """The step id (also the feature id of the names it makes)."""
        return self.step.id


def combinations(matrix: Mapping[str, Sequence[Any]] | None) -> list[dict[str, Any]]:
    """The matrix combinations in row-major order of its keys (the last key varies fastest); [{}] without one."""
    if not matrix:
        return [{}]
    keys = list(matrix)
    return [dict(zip(keys, values)) for values in itertools.product(*(list(matrix[k]) for k in keys))]


def _node_id(step: str, index: int | None, k: int | None) -> str:
    text = step if index is None else f"{step}[{index}]"
    return text if k is None else f"{text}@{k}"


def expand(
    pipeline: Pipeline,
    vars_: Mapping[str, Any],
    *,
    foreach_lists: Callable[[Step, Mapping[str, Any]], dict[str, list[Any]]] | None = None,
    weight: Callable[[Step], float] | None = None,
) -> list[Node]:
    """Every node of the pipeline for `vars_` (matrix values override them per combination). `foreach_lists`
    resolves a step's foreach mapping (lists, or $vars references) to lists; `weight(step)` is its op's cost."""
    combos = combinations(pipeline.matrix)
    multi = bool(pipeline.matrix)
    order = pipeline.order()
    nodes: dict[str, Node] = {}
    by_step: dict[tuple[str, int | None], list[str]] = {}
    for k, combo in enumerate(combos):
        kk = k if multi else None
        effective = {**dict(vars_), **combo}
        for sid in order:
            step = pipeline.steps[sid]
            if step.foreach:
                lists = foreach_lists(step, effective) if foreach_lists is not None else dict(step.foreach)
                lengths = {len(v) for v in lists.values()}
                if len(lengths) != 1 or 0 in lengths:
                    raise CadError(
                        "E_PIPELINE_INVALID",
                        f"steps.{sid}.foreach: the lists must be non-empty and of equal length, got {sorted(lengths)}",
                        "give every foreach name a list of the same length",
                    )
                n = lengths.pop()
                items = [{key: lists[key][i] for key in lists} for i in range(n)]
            else:
                items = [None]
            ids: list[str] = []
            for i, item in enumerate(items):
                index = i if item is not None else None
                nid = _node_id(sid, index, kk)
                node = Node(nid, step, kk, index, dict(item or {}), effective, combo)
                nodes[nid] = node
                ids.append(nid)
            by_step[(sid, kk)] = ids
        for sid in order:
            step = pipeline.steps[sid]
            deps = [d for dep in sorted(step.deps) for d in by_step.get((dep, kk), [])]
            for nid in by_step[(sid, kk)]:
                nodes[nid].deps = list(deps)
    _prioritise(nodes, weight)
    return list(nodes.values())


def _prioritise(nodes: Mapping[str, Node], weight: Callable[[Step], float] | None) -> None:
    children: dict[str, list[str]] = {nid: [] for nid in nodes}
    for nid, node in nodes.items():
        for dep in node.deps:
            children.setdefault(dep, []).append(nid)
    memo: dict[str, float] = {}

    def longest(nid: str) -> float:
        if nid in memo:
            return memo[nid]
        own = weight(nodes[nid].step) if weight is not None else 1.0
        memo[nid] = own + max((longest(c) for c in children.get(nid, ())), default=0.0)
        return memo[nid]

    for nid in nodes:
        nodes[nid].priority = longest(nid)


def select(nodes: Sequence[Node], only: Sequence[str] | None, from_step: str | None) -> set[str]:
    """The node ids to run: every node; with `only` the listed steps (step ids or node ids) and everything they
    depend on; with `from_step` that step, everything downstream of it and their upstream dependencies."""
    by_id = {n.id: n for n in nodes}
    if not only and not from_step:
        return set(by_id)
    children: dict[str, list[str]] = {n.id: [] for n in nodes}
    for n in nodes:
        for d in n.deps:
            children.setdefault(d, []).append(n.id)

    def matches(n: Node, names: Sequence[str]) -> bool:
        return n.id in names or n.base in names

    def upstream(ids: set[str]) -> set[str]:
        out = set(ids)
        todo = list(ids)
        while todo:
            for dep in by_id[todo.pop()].deps:
                if dep not in out:
                    out.add(dep)
                    todo.append(dep)
        return out

    chosen: set[str] = set(by_id)
    if only:
        chosen = upstream({n.id for n in nodes if matches(n, list(only))})
    if from_step:
        start = {n.id for n in nodes if matches(n, [from_step])}
        down = set(start)
        todo = list(start)
        while todo:
            for child in children.get(todo.pop(), ()):
                if child not in down:
                    down.add(child)
                    todo.append(child)
        chosen &= upstream(down)
    return chosen
