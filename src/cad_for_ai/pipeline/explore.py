"""Design exploration (section 8.15): grids for design.sweep, and the searches of design.search.

- `grid_points(grid)`: every combination of the grid in row-major order of its keys.
- `boundary(f, lo, hi, tol, max_evals)`: bisection to the smallest (or largest) value whose constraint holds, from
  the two ends of the range (one must hold and the other not); it ends when the bracket is narrower than `tol`, or
  when the midpoint snaps onto an end of the bracket (integer vars: a bracket one step wide is converged).
- `golden(f, lo, hi, tol, max_evals, maximize)`: golden-section search of a unimodal objective; infeasible points
  count as the worst value; one new evaluation per iteration.
- An evaluation whose run errored (or whose expression cannot be read) is unknown (`ok` None), never infeasible:
  bisection stops at it (not converged), golden-section search counts it as the worst and reports not converged.
- `metric_env(states, vars)`: the expression environment of one pipeline run: steps.<id> (a bare metric name of a
  step reads its data: steps.beam.max_deflection_mm), <id> alone for a step, vars, and metric names that exactly
  one step produced.
- `expr_problems(src, ...)`: the names of a sweep metric or search expression that no step of the pipeline can
  produce (checked against the steps' declared returns before anything runs), with did_you_mean candidates.
Evaluations are memoised by the value actually run (`Memo`, after `snap`), and every step call is cached by the
core; every request to a Memo is a cancellation point (`check`), memo hits included.
"""

from __future__ import annotations

import ast
import difflib
import itertools
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "Evaluation",
    "Memo",
    "boundary",
    "expr_problems",
    "golden",
    "grid_points",
    "metric_env",
    "reject_unknown_names",
    "step_returns",
]

_GOLDEN = (math.sqrt(5.0) - 1.0) / 2.0  # 0.618...
# Keys of a step's envelope that expressions may read besides its data (section 4.14 envelope roots).
_ENVELOPE_KEYS = ("data", "checks", "verdict", "findings", "models", "files", "ok", "error", "warn", "summary", "id")


def grid_points(grid: Mapping[str, Sequence[Any]]) -> list[dict[str, Any]]:
    """Every combination of the grid (row-major over its keys: the last key varies fastest)."""
    keys = list(grid)
    if not keys:
        return [{}]
    return [dict(zip(keys, values)) for values in itertools.product(*(list(grid[k]) for k in keys))]


class _StepView(dict):  # type: ignore[type-arg]
    """A step's envelope where a bare metric name reads data.<name> (envelope keys win)."""

    def __missing__(self, key: str) -> Any:
        data = dict.get(self, "data") or {}
        if key in data:
            return data[key]
        raise KeyError(key)

    def __contains__(self, key: object) -> bool:
        return dict.__contains__(self, key) or key in (dict.get(self, "data") or {})


def metric_env(steps: Mapping[str, Any], vars_: Mapping[str, Any]) -> dict[str, Any]:
    """The environment of sweep metrics and search expressions over one run (see the module docstring)."""
    views: dict[str, Any] = {}
    counts: dict[str, int] = {}
    merged: dict[str, Any] = {}
    for sid, env in steps.items():
        if isinstance(env, list):
            views[sid] = [_StepView(e) for e in env if isinstance(e, Mapping)]
            continue
        if not isinstance(env, Mapping):
            continue
        views[sid] = _StepView(env)
        for key, value in (env.get("data") or {}).items():
            counts[key] = counts.get(key, 0) + 1
            merged[key] = value
    out: dict[str, Any] = {k: v for k, v in merged.items() if counts[k] == 1}
    out.update(views)
    out["steps"] = views
    out["vars"] = dict(vars_)
    out["data"] = {k: v for k, v in merged.items() if counts[k] == 1}
    return out


# ---------------------------------------------------------------------------------------------------------------
# static checks of expression names


def step_returns(pipeline: Any) -> dict[str, frozenset[str] | None]:
    """The metric keys each step's op declares (None when unknown: an op without declared returns, such as a test
    stub, or an op that cannot be resolved)."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.registry import active

    out: dict[str, frozenset[str] | None] = {}
    for sid, step in pipeline.steps.items():
        try:
            spec = active().get(step.op)
        except CadError:
            out[sid] = None
            continue
        keys = frozenset(str(k) for k in (spec.returns or {}))
        out[sid] = keys or None
    return out


def _chain(node: ast.AST) -> list[str | int] | None:
    """The path of an attribute / subscript chain from its root name: a.b[1].c -> ["a", "b", 1, "c"]."""
    parts: list[str | int] = []
    cur = node
    while True:
        if isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        elif isinstance(cur, ast.Subscript):
            key = cur.slice
            if isinstance(key, ast.Constant) and isinstance(key.value, (str, int)) and not isinstance(key.value, bool):
                parts.append(key.value)
            else:
                parts.append(-1)  # a computed index: the rest of the path cannot be checked
            cur = cur.value
        elif isinstance(cur, ast.Name):
            parts.append(cur.id)
            return list(reversed(parts))
        else:
            return None


def _chains(tree: ast.AST) -> list[list[str | int]]:
    """The outermost name chains of an expression (function names and constants excluded)."""
    from cad_for_ai.core.expr import CONSTANTS, FUNCTIONS

    found: list[list[str | int]] = []

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.Call):
            for arg in node.args:
                visit(arg)
            for kw in node.keywords:
                visit(kw.value)
            return
        if isinstance(node, (ast.Attribute, ast.Subscript, ast.Name)):
            chain = _chain(node)
            if chain is not None:
                if not (len(chain) == 1 and (chain[0] in CONSTANTS or chain[0] in FUNCTIONS)):
                    found.append(chain)
                if isinstance(node, ast.Subscript):
                    visit(node.slice)
                return
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(tree)
    return found


def _close(name: str, known: Sequence[str]) -> list[str]:
    return difflib.get_close_matches(name, sorted(set(known)), n=3, cutoff=0.6)


def expr_problems(
    src: str,
    returns: Mapping[str, frozenset[str] | None],
    var_names: Sequence[str],
    foreach_steps: Sequence[str] = (),
) -> list[tuple[str, list[str]]]:
    """(problem, did_you_mean) for every name of expression `src` that no run of the pipeline can produce:
    an unknown step, var or metric, or a bare metric name that several steps produce. Steps whose returns are
    unknown accept any metric; a bare name is unknown only when every step's returns are known."""
    from cad_for_ai.core.expr import compile_expr

    tree = compile_expr(src).tree
    steps = list(returns)
    every_known = all(v is not None for v in returns.values())
    producers: dict[str, list[str]] = {}
    for sid, keys in returns.items():
        for key in keys or ():
            producers.setdefault(key, []).append(sid)
    problems: list[tuple[str, list[str]]] = []

    def metric(sid: str, key: str | int, where: str) -> None:
        keys = returns.get(sid)
        if keys is None or not isinstance(key, str) or key in keys or key in _ENVELOPE_KEYS:
            return
        problems.append((f"{where}: step {sid} returns no {key!r}", [f"{sid}.{k}" for k in _close(key, list(keys))]))

    def step_path(sid: str, rest: list[str | int], where: str) -> None:
        if sid in foreach_steps and rest and isinstance(rest[0], int):
            rest = rest[1:]  # one item of a foreach step
        if not rest or rest[0] == -1:
            return
        if rest[0] == "data":
            if len(rest) > 1:
                metric(sid, rest[1], where)
            return
        metric(sid, rest[0], where)

    for chain in _chains(tree):
        root = chain[0]
        where = ".".join(str(p) for p in chain if p != -1)
        if root == "vars":
            if len(chain) > 1 and isinstance(chain[1], str) and chain[1] not in var_names:
                problems.append((f"{where}: no var {chain[1]!r}", _close(chain[1], list(var_names))))
        elif root == "steps":
            if len(chain) > 1 and isinstance(chain[1], str):
                if chain[1] not in steps:
                    problems.append((f"{where}: no step {chain[1]!r}", _close(chain[1], steps)))
                else:
                    step_path(chain[1], chain[2:], where)
        elif root == "data":
            if len(chain) > 1 and isinstance(chain[1], str):
                key = chain[1]
                if key not in producers and every_known:
                    problems.append((f"{where}: no step returns {key!r}", _close(key, list(producers))))
                elif len(producers.get(key, ())) > 1:
                    alts = [f"{s}.{key}" for s in producers[key]]
                    problems.append((f"{where}: {key!r} comes from steps {', '.join(producers[key])}", alts))
        elif isinstance(root, str) and root in steps:
            step_path(root, chain[1:], where)
        elif isinstance(root, str) and root not in _ENVELOPE_KEYS:
            if len(producers.get(root, ())) > 1:
                alts = [f"{s}.{root}" for s in producers[root]]
                problems.append((f"{root}: comes from steps {', '.join(producers[root])}; name the step", alts))
            elif root not in producers and every_known:
                known = list(producers) + steps + [f"vars.{v}" for v in var_names]
                problems.append((f"{root}: no step returns it and no step has this id", _close(root, known)))
    return problems


def reject_unknown_names(spec: Any, src: str, param: str) -> None:
    """E_EXPR_INVALID when an expression names a step, var or metric no run of the pipeline can produce (checked
    against the steps' declared returns before anything runs), with did_you_mean."""
    from cad_for_ai.core.errors import CadError

    foreach = [sid for sid, step in spec.steps.items() if step.foreach]
    var_names = [*spec.vars, *(spec.matrix or {})]
    problems = expr_problems(src, step_returns(spec), var_names, foreach)
    if problems:
        text, close = problems[0]
        raise CadError(
            "E_EXPR_INVALID",
            f"{param} {src!r}: {text}" + (f" (and {len(problems) - 1} more)" if len(problems) > 1 else ""),
            "name <step>.<metric> with a metric the step's op returns (cadforai describe <op>)",
            param=param,
            did_you_mean=close,
        )


# ---------------------------------------------------------------------------------------------------------------
# searches


@dataclass
class Evaluation:
    """One evaluated point of a search: ok is True (feasible), False (infeasible) or None (unknown: the run
    errored, or its expression could not be read; `error` says why)."""

    x: float
    objective: float | None
    ok: bool | None
    verdict: str | None = None
    error: str | None = None
    code: str | None = None  # the error code of an unknown evaluation


@dataclass
class Memo:
    """Evaluations by the value actually run (a search never runs the same point twice).

    snap(x) is the value a request runs (integer vars round); check() is called on every request, memo hits
    included (a cancellation point: the call's timeout stops any loop)."""

    fn: Callable[[float], Evaluation]
    snap: Callable[[float], float] = float
    check: Callable[[], None] | None = None
    rows: list[Evaluation] = field(default_factory=list)
    seen: dict[float, Evaluation] = field(default_factory=dict)

    def __call__(self, x: float) -> Evaluation:
        if self.check is not None:
            self.check()
        value = float(self.snap(float(x)))
        key = round(value, 12)
        if key not in self.seen:
            ev = self.fn(value)
            self.seen[key] = ev
            self.rows.append(ev)
        return self.seen[key]

    @property
    def count(self) -> int:
        return len(self.rows)

    @property
    def errored(self) -> list[Evaluation]:
        """The evaluations whose result is unknown."""
        return [ev for ev in self.rows if ev.ok is None]


def boundary(f: Memo, lo: float, hi: float, tol: float, max_evals: int) -> tuple[Evaluation | None, bool, str]:
    """(best evaluation, converged, note): the feasible end of the final bracket between a feasible and an
    infeasible point (see the module docstring)."""
    a, b = f(lo), f(hi)
    unknown = [ev for ev in (a, b) if ev.ok is None]
    if unknown:
        ev = unknown[0]
        return None, False, f"the run at {ev.x:g} errored, so no bracket ({ev.error})"
    if a.ok == b.ok:
        note = "the constraint holds at both ends of the range" if a.ok else "the constraint fails at both ends"
        return None, False, note
    good, bad = (a, b) if a.ok else (b, a)
    side = "smallest" if good.x > bad.x else "largest"  # feasible above the bracket: its lower edge
    while abs(good.x - bad.x) > tol and f.count < max_evals:
        x = float(f.snap((good.x + bad.x) / 2.0))
        if x in (good.x, bad.x):  # the bracket cannot be split further (an integer var one step wide)
            return good, True, f"{side} value that holds"
        mid = f(x)
        if mid.ok is None:
            return good, False, f"{side} value that holds so far; stopped: the run at {mid.x:g} errored ({mid.error})"
        if mid.ok:
            good = mid
        else:
            bad = mid
    converged = abs(good.x - bad.x) <= tol
    return good, converged, f"{side} value that holds"


def golden(
    f: Memo, lo: float, hi: float, tol: float, max_evals: int, maximize: bool = False
) -> tuple[Evaluation | None, bool, str]:
    """(best evaluation, converged, note) of a golden-section search (see the module docstring)."""

    def score(ev: Evaluation) -> float:
        if not ev.ok or ev.objective is None or not math.isfinite(ev.objective):
            return math.inf
        return -ev.objective if maximize else ev.objective

    a, b = float(lo), float(hi)
    c = b - _GOLDEN * (b - a)
    d = a + _GOLDEN * (b - a)
    fc, fd = f(c), f(d)
    while abs(b - a) > tol and f.count < max_evals:
        if score(fc) <= score(fd):
            b, d, fd = d, c, fc
            c = b - _GOLDEN * (b - a)
            fc = f(c)
        else:
            a, c, fc = c, d, fd
            d = a + _GOLDEN * (b - a)
            fd = f(d)
    feasible = [ev for ev in f.rows if score(ev) < math.inf]
    if not feasible:
        return None, False, "no evaluated point is feasible"
    best = min(feasible, key=score)
    converged = abs(b - a) <= tol and not f.errored
    note = "maximum" if maximize else "minimum"
    if f.errored:
        note += f" among the runs that did not error ({len(f.errored)} errored)"
    return best, converged, note
