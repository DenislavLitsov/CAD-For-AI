"""Whole-file validation of pipelines and composite ops (section 5.2, step 1): schema, names and step ids, op
names, each step's literal params against its op's schema and the names of its $ / = params, `save` on ops that
produce a model, `defaults` keys some step's op takes, $ references, expressions, needs, foreach lists, outputs and
cycles. Every problem comes back in one E_PIPELINE_INVALID (msg joined with "; ", and one candidates row per
problem, which the 120-token error rule never cuts), or E_PIPELINE_CYCLE when a cycle is the only problem.

The dependencies of a step are the steps named by its $ references (also inside $baseline.<step>), by the
steps.<id> and baseline.<id> names of its = expressions, `when` and `assert` expressions, and by `needs`.
"""

from __future__ import annotations

import ast
import difflib
from collections.abc import Iterable, Mapping
from typing import Any

from cad_for_ai.core.errors import CadError
from cad_for_ai.pipeline import refs
from cad_for_ai.pipeline.spec import (
    ID_RE,
    NAME_RE,
    RESERVED_IDS,
    STEP_OPTION_DEFAULTS,
    Pipeline,
    Step,
)

__all__ = ["build_pipeline", "raise_problems", "step_deps"]

_MAX_SHOWN = 40


def _row(problem: str) -> dict[str, str]:
    """A candidates row {"at", "problem"} of a "<location>: <message>" problem text."""
    head, sep, rest = problem.partition(": ")
    if sep and head and " " not in head:
        return {"at": head, "problem": rest}
    return {"at": "", "problem": problem}


def raise_problems(problems: list[str], source: str, code: str = "E_PIPELINE_INVALID") -> None:
    """Raise one CadError listing every problem (nothing when the list is empty): msg joins them with "; " and
    every problem is also a candidates row (the renderer may shorten msg, never the rows)."""
    if not problems:
        return
    shown = problems[:_MAX_SHOWN]
    more = f"; and {len(problems) - len(shown)} more" if len(problems) > len(shown) else ""
    where = f"{source}: " if source and source != "inline" else ""
    fix = (
        "remove one of the dependencies listed (needs, $ references or steps.<id> names)"
        if code == "E_PIPELINE_CYCLE"
        else "fix every problem in candidates and run again (cadforai describe <op> lists an op's params)"
    )
    raise CadError(
        code,
        f"{where}{len(problems)} problem(s): " + "; ".join(shown) + more,
        fix,
        candidates=[_row(p) for p in shown],
    )


def _strings(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value]


def _expr_names(src: str) -> tuple[set[str], set[str], set[str], set[str]]:
    """(steps ids, baseline ids, vars names, item names) an expression reads; raises E_EXPR_INVALID."""
    from cad_for_ai.core.expr import compile_expr, names

    expr = compile_expr(src)
    found = names(expr)
    steps = {n.split(".", 1)[1] for n in found if n.startswith("steps.")}
    baseline = {n.split(".", 1)[1] for n in found if n.startswith("baseline.")}
    var_names: set[str] = set()
    item_names: set[str] = set()
    for node in ast.walk(expr.tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id == "vars":
                var_names.add(node.attr)
            elif node.value.id == "item":
                item_names.add(node.attr)
    return steps, baseline, var_names, item_names


def step_deps(step: Step) -> set[str]:
    """The step ids `step` depends on (recomputed from its fields; ignores parse errors)."""
    deps: set[str] = set(step.needs)
    dollars, exprs = refs.scan(step.params)
    d2, e2 = refs.scan(step.foreach or {})
    for text in dollars + d2:
        try:
            ref = refs.parse_dollar(text)
        except CadError:
            continue
        if ref.step is not None:
            deps.add(ref.step)
    for src in exprs + e2 + ([step.when] if step.when else []) + list(step.asserts):
        try:
            steps, baseline, _, _ = _expr_names(src)
        except CadError:
            continue
        deps |= steps | baseline
    deps.discard(step.id)
    return deps


class _Checker:
    def __init__(self, raw: Mapping[str, Any], source: str, composite: bool) -> None:
        self.raw = raw
        self.source = source
        self.composite = composite
        self.problems: list[str] = []
        self.var_reads: set[str] = set()  # var names read by $vars refs and expressions

    def add(self, where: str, msg: str) -> None:
        self.problems.append(f"{where}: {msg}" if where else msg)


def _schema_problems(raw: Any, composite: bool) -> list[str]:
    from cad_for_ai.core.schemas import problems
    from cad_for_ai.pipeline.schema import composite_schema, pipeline_schema

    schema = composite_schema() if composite else pipeline_schema()
    found = problems(raw, schema)
    return [p.replace("$.", "", 1) if p.startswith("$.") else p for p in found]


def _parse_steps(raw: Mapping[str, Any], chk: _Checker, timeout: float | None, retries: int) -> dict[str, Step]:
    steps: dict[str, Step] = {}
    raw_steps = raw.get("steps")
    if not isinstance(raw_steps, Mapping):
        return steps
    for sid, body in raw_steps.items():
        sid = str(sid)
        where = f"steps.{sid}"
        if not ID_RE.match(sid):
            chk.add(where, f"step id {sid!r} must match [a-z][a-z0-9_]* (it becomes the feature id)")
        elif sid in RESERVED_IDS:
            chk.add(where, f"step id {sid!r} is reserved ({', '.join(RESERVED_IDS)})")
        if not isinstance(body, Mapping):
            continue
        op = body.get("op")
        if not isinstance(op, str) or not op:
            continue
        foreach = body.get("foreach")
        step = Step(
            id=sid,
            op=op,
            params=dict(body.get("with") or {}) if isinstance(body.get("with"), Mapping) else {},
            asserts=_strings(body.get("assert")),
            needs=_strings(body.get("needs")),
            foreach=dict(foreach) if isinstance(foreach, Mapping) else None,
            when=body.get("when") if isinstance(body.get("when"), str) else None,
            save=body.get("save") if isinstance(body.get("save"), str) else None,
            timeout_s=float(body["timeout_s"]) if _number(body.get("timeout_s")) else timeout,
            retries=int(body["retries"]) if isinstance(body.get("retries"), int) else retries,
            repeat=int(body["repeat"]) if isinstance(body.get("repeat"), int) else 1,
            cont=bool(body.get("continue", True)),
        )
        steps[sid] = step
    return steps


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_op(step: Step, chk: _Checker, defaults: Mapping[str, Any]) -> Any:
    from cad_for_ai.core.registry import active

    where = f"steps.{step.id}"
    try:
        spec = active().get(step.op)
    except CadError as err:
        hint = f" (did you mean {', '.join(err.did_you_mean)}?)" if err.did_you_mean else ""
        chk.add(where, f"{err.msg}{hint}")
        return None
    if spec.stability == "planned":
        chk.add(where, f"{spec.name} is a reserved contract that no installed plugin implements yet")
        return None
    if step.retries and not spec.cacheable:
        chk.add(where, f"retries apply to idempotent ops; {spec.name} acts on the outside world (cacheable=false)")
    literal = {k: v for k, v in step.params.items() if not refs.is_dynamic(v)}
    deferred = {k for k in step.params if k not in literal}
    schema_ = spec.params_schema or {}
    props = schema_.get("properties") or {}
    open_schema = not props and bool(schema_.get("additionalProperties", False))  # e.g. a test stub: any params
    for key in sorted(deferred):  # names of $ / = params: their values are checked when the step runs
        if not open_schema and key not in props:
            chk.add(f"{where}.with", f"unknown param {key!r}{_close(key, props)}")
    if step.save:
        if spec.produces is None and not open_schema:
            chk.add(f"{where}.save", f"{spec.name} produces no model; drop save")
        else:
            literal["save_as"] = step.save
    from cad_for_ai.core import schema

    try:
        schema.coerce(spec, literal, defaults)
    except CadError as err:
        for part in err.msg.split("; "):
            if any(part.startswith(f"missing required param '{d}'") for d in deferred):
                continue
            chk.add(f"{where}.with", part)
    return spec


def _check_refs(
    step: Step,
    chk: _Checker,
    steps: Mapping[str, Step],
    var_names: set[str],
    inputs: Mapping[str, Any],
) -> None:
    where = f"steps.{step.id}"
    item_names = set((step.foreach or {}).keys())
    dollars, exprs = refs.scan(step.params)
    fd, fe = refs.scan(step.foreach or {})
    for text in dollars + fd:
        try:
            ref = refs.parse_dollar(text)
        except CadError as err:
            chk.add(where, err.msg)
            continue
        _check_dollar(ref, where, chk, steps, var_names, item_names, inputs, self_id=step.id)
    for src in exprs + fe:
        _check_expr(src, where, chk, steps, var_names, item_names, step.id)
    if step.when:
        _check_expr(step.when, f"{where}.when", chk, steps, var_names, item_names, step.id, extra={"has_baseline"})
    for src in step.asserts:
        _check_expr(src, f"{where}.assert", chk, steps, var_names, item_names, step.id, own=True)
    for dep in step.needs:
        if dep not in steps:
            chk.add(f"{where}.needs", f"no step {dep!r}{_close(dep, steps)}")
    if step.foreach:
        lengths = set()
        for key, value in step.foreach.items():
            if not ID_RE.match(str(key)):
                chk.add(f"{where}.foreach", f"item name {key!r} must match [a-z][a-z0-9_]*")
            if isinstance(value, (list, tuple)):
                if not value:
                    chk.add(f"{where}.foreach", f"{key}: the list is empty")
                lengths.add(len(value))
        if len(lengths) > 1:
            chk.add(f"{where}.foreach", f"the lists have different lengths {sorted(lengths)} (items are zipped)")


def _close(name: str, known: Iterable[str]) -> str:
    close = difflib.get_close_matches(name, list(known), n=2, cutoff=0.6)
    return f" (did you mean {', '.join(close)}?)" if close else ""


def _check_dollar(
    ref: refs.DollarRef,
    where: str,
    chk: _Checker,
    steps: Mapping[str, Step],
    var_names: set[str],
    item_names: set[str],
    inputs: Mapping[str, Any],
    self_id: str | None = None,
) -> None:
    root = ref.root
    head = str(ref.path[0]) if ref.path else ""
    if root == "vars":
        chk.var_reads.add(head)
        if head not in var_names:
            chk.add(where, f"{ref.text}: no var {head!r}{_close(head, var_names)}")
    elif root == "item":
        if head not in item_names:
            chk.add(
                where, f"{ref.text}: $item reads the step's foreach names ({', '.join(sorted(item_names)) or 'none'})"
            )
    elif root == "inputs":
        if not chk.composite:
            chk.add(where, f"{ref.text}: $inputs exists in composite ops only")
        elif head not in inputs:
            chk.add(where, f"{ref.text}: no input {head!r}{_close(head, inputs)}")
    elif root == "baseline":
        if head not in steps:
            chk.add(where, f"{ref.text}: no step {head!r}{_close(head, steps)}")
    elif root not in steps:
        chk.add(where, f"{ref.text}: no step {root!r}{_close(root, steps)}")
    elif root == self_id:
        chk.add(where, f"{ref.text}: a step cannot read its own output")


def _check_expr(
    src: str,
    where: str,
    chk: _Checker,
    steps: Mapping[str, Step],
    var_names: set[str],
    item_names: set[str],
    self_id: str,
    *,
    own: bool = False,
    extra: set[str] | None = None,
) -> None:
    try:
        used_steps, used_baseline, used_vars, used_items = _expr_names(src)
    except CadError as err:
        chk.add(where, err.msg)
        return
    chk.var_reads |= used_vars
    for sid in sorted(used_steps | used_baseline):
        if sid not in steps:
            chk.add(where, f"{src!r}: no step {sid!r}{_close(sid, steps)}")
        elif sid == self_id and sid in used_steps and not own:
            chk.add(where, f"{src!r}: a step cannot read its own output")
    for name in sorted(used_vars):
        if name not in var_names:
            chk.add(where, f"{src!r}: no var {name!r}{_close(name, var_names)}")
    for name in sorted(used_items):
        if name not in item_names:
            chk.add(where, f"{src!r}: no foreach name {name!r}")


def _cycle(steps: Mapping[str, Step]) -> list[str] | None:
    """A dependency cycle as a list of step ids (first repeated at the end), or None."""
    color: dict[str, int] = {}
    stack: list[str] = []

    def visit(sid: str) -> list[str] | None:
        color[sid] = 1
        stack.append(sid)
        for dep in sorted(steps[sid].deps):
            if dep not in steps:
                continue
            if color.get(dep) == 1:
                return stack[stack.index(dep) :] + [dep]
            if color.get(dep, 0) == 0:
                found = visit(dep)
                if found:
                    return found
        stack.pop()
        color[sid] = 2
        return None

    for sid in steps:
        if color.get(sid, 0) == 0:
            found = visit(sid)
            if found:
                return found
    return None


def build_pipeline(
    raw: Any,
    *,
    source: str = "inline",
    problems: Iterable[str] = (),
    composite: bool = False,
    name: str | None = None,
    extra_vars: Iterable[str] = (),
    config_defaults: Mapping[str, Any] | None = None,
) -> Pipeline:
    """Validate a parsed pipeline (or composite op) document and build the Pipeline; raises E_PIPELINE_INVALID
    with every problem, or E_PIPELINE_CYCLE when a cycle is the only one. `name` names inline step sets;
    `extra_vars` are var names given by the caller (design.run vars, design.sweep grid keys)."""
    chk = _Checker(raw if isinstance(raw, Mapping) else {}, source, composite)
    chk.problems.extend(problems)
    if not isinstance(raw, Mapping):
        chk.add("", "the document must be a JSON object (mapping)")
        raise_problems(chk.problems, source)
    chk.problems.extend(_schema_problems(raw, composite))
    pipe_name = name or raw.get("name")
    if composite and not pipe_name:
        op = raw.get("op") if isinstance(raw.get("op"), Mapping) else {}
        pipe_name = str(op.get("name", "composite")).replace(".", "-")
    if not isinstance(pipe_name, str) or not NAME_RE.match(pipe_name):
        if name is None and "name" in raw:
            pass  # the schema reported it
        pipe_name = "pipeline"
    defaults_raw = raw.get("defaults") if isinstance(raw.get("defaults"), Mapping) else {}
    timeout = defaults_raw.get("timeout_s")
    retries = defaults_raw.get("retries", 0)
    if timeout is not None and not (_number(timeout) and timeout > 0):
        chk.add("defaults.timeout_s", "must be a number > 0")
        timeout = None
    if not isinstance(retries, int) or isinstance(retries, bool) or retries < 0:
        chk.add("defaults.retries", "must be an integer >= 0")
        retries = 0
    op_defaults = {k: v for k, v in defaults_raw.items() if k not in STEP_OPTION_DEFAULTS}
    steps = _parse_steps(raw, chk, float(timeout) if timeout is not None else None, int(retries))
    if not steps and isinstance(raw.get("steps"), Mapping) and not raw["steps"]:
        chk.add("steps", "a pipeline needs at least one step")
    var_values = dict(raw.get("vars") or {}) if isinstance(raw.get("vars"), Mapping) else {}
    matrix = dict(raw.get("matrix") or {}) if isinstance(raw.get("matrix"), Mapping) else None
    var_names = set(var_values) | set(extra_vars) | set(matrix or {})
    inputs = dict(raw.get("inputs") or {}) if isinstance(raw.get("inputs"), Mapping) else {}
    layered = {**dict(config_defaults or {}), **op_defaults}
    specs = []
    for step in steps.values():
        specs.append(_check_op(step, chk, layered))
        _check_refs(step, chk, steps, var_names, inputs)
        step.deps = step_deps(step)
    _check_defaults(op_defaults, specs, chk)
    outputs = dict(raw.get("outputs") or {}) if isinstance(raw.get("outputs"), Mapping) else {}
    for key, value in outputs.items():
        for text in refs.scan(value)[0]:
            try:
                ref = refs.parse_dollar(text)
            except CadError as err:
                chk.add(f"outputs.{key}", err.msg)
                continue
            _check_dollar(ref, f"outputs.{key}", chk, steps, var_names, set(), inputs)
    returns = dict(raw.get("returns") or {}) if isinstance(raw.get("returns"), Mapping) else {}
    for key, spec in returns.items():
        text = spec.get("from") if isinstance(spec, Mapping) else None
        if not isinstance(text, str) or not text.startswith("$"):
            continue
        try:
            ref = refs.parse_dollar(text)
        except CadError as err:
            chk.add(f"returns.{key}", err.msg)
            continue
        _check_dollar(ref, f"returns.{key}", chk, steps, var_names, set(), inputs)
    for i, plugin in enumerate(raw.get("plugins") or []):
        text = str(plugin).replace("\\", "/")
        if text.startswith("/") or ":" in text or ".." in text.split("/"):
            chk.add(f"plugins[{i}]", f"{plugin!r}: plugins are workspace-relative files")
    cycle = _cycle(steps)
    if cycle is not None:
        msg = "steps form a cycle: " + " -> ".join(cycle)
        if chk.problems:
            chk.problems.append(msg)
        else:
            raise_problems([msg], source, "E_PIPELINE_CYCLE")
    raise_problems(chk.problems, source)
    return Pipeline(
        name=str(pipe_name),
        steps=steps,
        description=str(raw.get("description") or ""),
        vars=var_values,
        defaults=op_defaults,
        step_timeout_s=float(timeout) if timeout is not None else None,
        step_retries=int(retries),
        matrix={str(k): list(v) for k, v in matrix.items()} if matrix else None,
        baseline=str(raw["baseline"]) if isinstance(raw.get("baseline"), str) else None,
        plugins=[str(p) for p in raw.get("plugins") or []],
        outputs=outputs,
        source=source,
        op=dict(raw["op"]) if isinstance(raw.get("op"), Mapping) else None,
        inputs=inputs,
        returns=returns,
        raw=dict(raw),
        var_reads=set(chk.var_reads),
    )


def _check_defaults(op_defaults: Mapping[str, Any], specs: list[Any], chk: _Checker) -> None:
    """A `defaults` key that no step's op takes applies to nothing (a misspelt name): report it. Skipped when a
    step's op is unknown or takes any parameter (its schema lists no properties)."""
    if not op_defaults or not specs or any(spec is None for spec in specs):
        return
    taken: set[str] = set()
    for spec in specs:
        props = (spec.params_schema or {}).get("properties") or {}
        if not props:
            return
        taken |= set(props)
    for key in op_defaults:
        if key not in taken:
            chk.add(f"defaults.{key}", f"no step's op takes this parameter{_close(str(key), taken)}")
