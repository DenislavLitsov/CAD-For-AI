"""The pipeline engine behind design.run (section 5.2, steps 2-5).

Plan: foreach and matrix expansion (pipeline.plan), selection by `only` / `from_step`. Execute: ready nodes run on
threads in critical-path order, each step through core.execute (pipeline.calls: cache hits return at once, misses go
to the pool when the core can reproduce the op there); at most `workers` at once.
- An op error marks the node `error` and its dependents `skipped`; so does a failed $ reference or `when`.
- A failed assertion marks the node `fail`, but its outputs exist, so dependents still run.
- An op verdict fail makes the node `fail`, incomplete `incomplete`, warn (or an assertion inside its accuracy
  band) `warn`; otherwise `ok`. `when` false: `skipped` (its dependents too).
- `continue: false` on a node that fails or errors skips every node not started yet.
- `retries` re-runs an erroring idempotent op; `repeat` N runs it N times uncached and compares the outputs
  (data, model refs, file digests): differences warn W_NONDETERMINISTIC, and the assertion `deterministic` fails.
The run verdict: fail when a node failed or errored; else incomplete, warn, pass by the same order. A pass needs at
least one assertion or step with a verdict of its own (`judged`). Without any, and when no node ran, it is null.
Record: runs/r-<hex>/run.json with every node's result (dry runs, sweeps and searches are not recorded), then the
baseline comparison (pipeline.baseline). The trust-critical warnings of the steps' envelopes (W_UNITS_ASSUMED,
W_VERSION_RACE, ...) are kept per node (`NodeState.notes`) and `critical_warnings` merges them into one warning per
code naming the steps, which the calling op re-raises with ctx.warn. An output whose reference cannot be resolved is
null with W_OUTPUT_UNRESOLVED. Steps that start from the same step and change it save versions of one name:
pipeline.variants says at the end of the run which of them the name means.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.reads import recording
from cad_for_ai.core.result import Check
from cad_for_ai.pipeline import baseline as baselines
from cad_for_ai.pipeline import calls, refs
from cad_for_ai.pipeline.plan import COST_WEIGHTS, Node, expand, select
from cad_for_ai.pipeline.spec import Pipeline, Step
from cad_for_ai.pipeline.variants import VERSION_RE, Made, left_out, whole_models

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.core.quantity import Ending

__all__ = ["NodeState", "RunOutcome", "checks_passed", "critical_warnings", "run_pipeline", "status_counts"]

_SUMMARY_CHARS = 80
_ERROR_CHARS = 160  # of an error or a warning: the advice stands in its second half
_VERDICT_OF = {"fail": "fail", "error": "fail", "incomplete": "incomplete", "warn": "warn"}
# Kinds that hold the parts they are made of. A drawing, a toolpath, an outline or a coloured surface only shows them.
# So do two solids: a zone for the slicer, and what an op makes beside a part (OpSpec.derived: an overlap, a lighter
# part).
_HOLDS_PARTS = frozenset({"brep", "mesh", "asm"})


@dataclass
class NodeState:
    """The state of one node: status, its result environment (for references and expressions), its primary
    output ($step), result id, cache flag, one-line summary, the run.json record and its failures."""

    node: Node
    status: str = "pending"  # pending running ok warn fail incomplete error skipped planned
    env: dict[str, Any] | None = None
    # `env` for what is judged and shown: inside a check a file has the name that the step gave it (check_files.as_judged)
    said: dict[str, Any] | None = None
    primary: Any = None
    rid: str | None = None
    cached: bool | None = None
    summary: str = ""
    failed: list[dict[str, Any]] = field(default_factory=list)
    # as `failed`, for a step whose op has answered although a step inside it could not run
    hidden: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)
    notes: list[dict[str, Any]] = field(default_factory=list)  # trust-critical warnings of the step's envelope
    method: str | None = None  # the method of the step's result
    ms: int = 0
    deterministic: bool | None = None
    made: Made | None = None  # the models it saved, and what they were made from
    plain: tuple[str, ...] = ()  # the versions that plain names in its parameters stood for
    judged: int = 0  # assertions evaluated, plus one when the op gave a verdict of its own
    held: int = 0  # those that pass

    def row(self) -> list[Any]:
        """[step, status, summary, cached, model] (the steps table of design.run). The model is what "$step" means; a
        step that makes several others and no main one has them all, and a step that is only planned has none yet."""
        models = ((self.env or {}).get("models") or {}) if self.status != "planned" else {}
        model = models.get("out") or ", ".join(map(str, models.values())) or None
        return [self.node.id, self.status, self.summary, self.cached, model]

    def record(self) -> dict[str, Any]:
        """The node's entry of run.json."""
        env = self.env or {}
        out: dict[str, Any] = {
            "step": self.node.base,
            "op": self.node.step.op,
            "status": self.status,
            "summary": self.summary,
        }
        if self.node.k is not None:
            out["k"] = self.node.k
            out["combo"] = dict(self.node.combo)
        if self.node.index is not None:
            out["index"] = self.node.index
            out["item"] = dict(self.node.item)
        if self.rid:
            out["result"] = self.rid
        if self.cached is not None:
            out["cached"] = self.cached
        if env:
            out["verdict"] = env.get("verdict")
            out["data"] = env.get("data") or {}
            out["models"] = env.get("models") or {}
            out["files"] = env.get("files") or {}
        if self.failed:
            out["failed"] = list(self.failed)
        out["ms"] = self.ms
        return out


@dataclass
class RunOutcome:
    """What design.run reports."""

    rid: str
    name: str
    verdict: str | None
    states: list[NodeState]
    failed: list[dict[str, Any]]
    outputs: dict[str, Any]
    vs_baseline: list[list[Any]] | None
    baseline: str | None
    dry_run: bool = False
    warnings: list[dict[str, Any]] = field(default_factory=list)
    record_path: str | None = None
    hidden: list[dict[str, Any]] = field(default_factory=list)  # NodeState.hidden, for who judges the answer

    @property
    def judged(self) -> int:
        """Assertions and step verdicts that were evaluated in this run."""
        return sum(s.judged for s in self.states)

    @property
    def held(self) -> int:
        """Those of `judged` that pass."""
        return sum(s.held for s in self.states)

    @property
    def ran(self) -> bool:
        """Whether any step has a result."""
        return any(s.env is not None for s in self.states)

    def rows(self) -> list[list[Any]]:
        """The steps table rows."""
        return [s.row() for s in self.states]

    def summary(self) -> str:
        """ "FAIL 11 steps: 10 ok, 1 fail (load[1]: safety_factor >= 2, 1.96); 4 cached" (<= 160 chars)."""
        counts = status_counts(self.states)
        n = len(self.states)
        if self.dry_run:
            cached = sum(1 for s in self.states if s.cached)
            unknown = sum(1 for s in self.states if s.cached is None and s.status == "planned")
            text = f"DRY RUN {n} steps: {cached} cached, {n - cached - unknown} to run"
            if unknown:
                text += f", {unknown} unknown"
            return text
        parts = [f"{counts[k]} {k}" for k in ("ok", "warn", "incomplete", "fail", "error", "skipped") if counts.get(k)]
        head = f"{self.verdict.upper()} " if self.verdict else ""
        text = f"{head}{n} steps: {', '.join(parts)}"
        if self.verdict is None and self.ran:
            text += ", nothing checked"
        if self.failed:
            first = self.failed[0]
            if "assert" in first:
                detail = f"{first['step']}: {first['assert']}"
                lhs = next((v for k, v in first.items() if k == "lhs" or k.startswith("lhs_")), None)
                if lhs is not None:
                    detail += f", got {_short_value(lhs)}"
            elif "error" in first:
                detail = f"{first['step']}: {first['error']}"
            else:
                detail = f"{first['step']}: verdict {first.get('verdict')}"
            text += f" ({detail})"
        cached = sum(1 for s in self.states if s.cached)
        if cached:
            text += f"; {cached} cached"
        return text if len(text) <= 160 else text[:157] + "..."


def _short_value(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.6g}"
    text = json.dumps(value, default=str) if not isinstance(value, str) else value
    return text if len(text) <= 24 else text[:21] + "..."


def status_counts(states: Sequence[NodeState]) -> dict[str, int]:
    """Number of nodes per status."""
    out: dict[str, int] = {}
    for s in states:
        out[s.status] = out.get(s.status, 0) + 1
    return out


def _run_verdict(states: Sequence[NodeState]) -> str | None:
    statuses = {s.status for s in states}
    if statuses & {"fail", "error"}:
        return "fail"
    if "incomplete" in statuses:
        return "incomplete"
    if "warn" in statuses:
        return "warn"
    if any(s.judged for s in states):
        return "pass"
    return None  # the steps only built or measured, or none ran: nothing was checked


def checks_passed(held: int, judged: int, sev: Literal["fail", "warn"] = "warn") -> list[Check]:
    """The one check row of a run: how many of its assertions and step verdicts hold. Empty when nothing was judged."""
    if not judged:
        return []
    why = "assertions and steps with a verdict that hold, of those evaluated"
    return [Check("design.checks_passed", held, judged, "==", sev=sev, why=why)]


def critical_warnings(
    states: Sequence[NodeState], runs: int = 1, told: Sequence[Mapping[str, Any]] = ()
) -> list[dict[str, Any]]:
    """The trust-critical warnings of the steps' envelopes, one per code: {"code", "msg", "steps"}; msg names the
    steps (and how many of `runs` pipeline runs raised it, for sweeps and searches) and quotes the first message.
    `told`: warnings of the run itself that the caller passes on in full (RunOutcome.warnings)."""
    by_code: dict[str, dict[str, Any]] = {}
    for st in states:
        for w in st.notes:
            if w in told:
                continue
            code = str(w.get("code"))
            entry = by_code.setdefault(code, {"code": code, "first": str(w.get("msg") or ""), "steps": [], "n": 0})
            if st.node.base not in entry["steps"]:
                entry["steps"].append(st.node.base)
            entry["n"] += 1
    out = []
    for code, entry in by_code.items():
        where = f"steps {', '.join(entry['steps'][:6])}"
        if runs > 1:
            where += f" ({entry['n']} of the runs' steps)"
        msg = _one_line(f"{where}: {entry['first']}", _ERROR_CHARS)
        out.append({"code": code, "msg": msg, "steps": list(entry["steps"])})
    return out


def _one_line(text: Any, most: int = _SUMMARY_CHARS) -> str:
    line = " ".join(str(text or "").split())
    return line if len(line) <= most else line[: most - 3] + "..."


class _Engine:
    def __init__(
        self,
        ctx: Ctx,
        pipeline: Pipeline,
        *,
        vars_override: Mapping[str, Any] | None,
        only: Sequence[str] | None,
        from_step: str | None,
        baseline_setting: str | None,
        dry_run: bool,
        workers: int | None,
        inputs: Mapping[str, Any] | None,
    ) -> None:
        self.ctx = ctx
        self.p = pipeline
        self.vars = {**pipeline.vars, **dict(vars_override or {})}
        self.only = list(only) if only else None
        self.from_step = from_step
        self.dry_run = dry_run
        self.workers = calls.available_workers(ctx, workers)
        self.inputs = dict(inputs or {})
        self.ws = ctx.workspace
        self.cache = bool(getattr(ctx.opts, "cache", True)) if ctx.opts is not None else True
        setting = baseline_setting if baseline_setting is not None else pipeline.baseline
        self.baseline_id, self.baseline_run = baselines.resolve(self.ws, pipeline.name, setting)
        self.lock = threading.Lock()
        self.stop: str | None = None
        self.specs: dict[str, Any] = {}
        self.out_warnings: list[dict[str, Any]] = []

    # -- planning -------------------------------------------------------------------------------------------------
    def spec(self, op: str) -> Any:
        if op not in self.specs:
            from cad_for_ai.core.registry import active

            self.specs[op] = active().get(op)
        return self.specs[op]

    def weight(self, step: Step) -> float:
        try:
            return COST_WEIGHTS.get(self.spec(step.op).cost, 2.0)
        except CadError:
            return 2.0

    def foreach_lists(self, step: Step, vars_: Mapping[str, Any]) -> dict[str, list[Any]]:
        out: dict[str, list[Any]] = {}
        for key, value in (step.foreach or {}).items():
            if isinstance(value, str):
                resolved = refs.resolve_value(
                    value,
                    lambda text: self._vars_ref(text, vars_),
                    lambda src, unit: self._evaluate(src, {"vars": dict(vars_)}, unit),
                    refs.unit_of(str(key)),
                )
            else:
                resolved = value
            if not isinstance(resolved, (list, tuple)):
                raise CadError(
                    "E_PIPELINE_INVALID",
                    f"steps.{step.id}.foreach.{key}: expected a list, got {type(resolved).__name__}",
                    "give foreach names lists (or $vars references to lists)",
                )
            out[str(key)] = list(resolved)
        return out

    def _vars_ref(self, text: str, vars_: Mapping[str, Any]) -> Any:
        ref = refs.parse_dollar(text)
        if ref.root != "vars":
            raise CadError("E_PIPELINE_INVALID", f"{text}: foreach lists may read $vars only", "use $vars.<name>")
        return refs.get_path(vars_, ref.path, text)

    def plan(self) -> list[Node]:
        nodes = expand(self.p, self.vars, foreach_lists=self.foreach_lists, weight=self.weight)
        names = {n.id for n in nodes} | {n.base for n in nodes}
        for label, values in (("only", self.only or []), ("from_step", [self.from_step] if self.from_step else [])):
            unknown = [v for v in values if v not in names]
            if unknown:
                import difflib

                raise CadError(
                    "E_PARAM_RANGE",
                    f"{label}: no step {unknown[0]!r} in pipeline {self.p.name}",
                    "pass step ids of the pipeline",
                    param=label,
                    allowed=sorted({n.base for n in nodes})[:30],
                    did_you_mean=difflib.get_close_matches(unknown[0], sorted(names), n=3, cutoff=0.6),
                )
        return nodes

    # -- environments ---------------------------------------------------------------------------------------------
    def steps_view(self, k: int | None, judged: bool = False) -> dict[str, Any]:
        view: dict[str, Any] = {}
        grouped: dict[str, list[NodeState]] = {}
        for st in self.states.values():
            if st.node.k != k or st.env is None:
                continue
            grouped.setdefault(st.node.base, []).append(st)
        for base, items in grouped.items():
            step = self.p.steps[base]
            if step.foreach:
                items.sort(key=lambda s: s.node.index or 0)
                view[base] = [s.said if judged else s.env for s in items]
            else:
                view[base] = items[0].said if judged else items[0].env
        return view

    def baseline_record(self, step: str, k: int | None) -> Mapping[str, Any] | None:
        if self.baseline_run is None:
            return None
        recorded = self.baseline_run.get("steps") or {}
        for key in ([f"{step}@{k}"] if k is not None else []) + [step]:
            rec = recorded.get(key)
            if isinstance(rec, Mapping):
                return rec
        items = sorted(
            (v for kk, v in recorded.items() if isinstance(v, Mapping) and v.get("step") == step and v.get("k") == k),
            key=lambda v: v.get("index") or 0,
        )
        if items:
            return {"items": items}
        return None

    def baseline_view(self, k: int | None) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for sid in self.p.steps:
            rec = self.baseline_record(sid, k)
            if rec is None:
                continue
            if "items" in rec:
                out[sid] = [_record_env(r) for r in rec["items"]]
            else:
                out[sid] = _record_env(rec)
        return out

    def expr_env(self, node: Node, judged: bool = False) -> dict[str, Any]:
        return {
            "vars": dict(node.vars),
            "item": dict(node.item),
            "steps": self.steps_view(node.k, judged),
            "baseline": self.baseline_view(node.k),
            "inputs": dict(self.inputs),
            "has_baseline": self.baseline_run is not None,
        }

    def _evaluate(self, src: str, env: Mapping[str, Any], unit: Ending = ()) -> Any:
        from cad_for_ai.core.expr import compile_expr, evaluate

        return evaluate(compile_expr(src), env, unit)

    def dollar(self, node: Node, text: str) -> Any:
        ref = refs.parse_dollar(text)
        if ref.root == "vars":
            return refs.get_path(node.vars, ref.path, text)
        if ref.root == "item":
            return refs.get_path(node.item, ref.path, text)
        if ref.root == "inputs":
            return refs.get_path(self.inputs, ref.path, text)
        if ref.root == "baseline":
            step = str(ref.path[0])
            rec = self.baseline_record(step, node.k)
            if rec is None:
                raise CadError(
                    "E_REF_NOT_FOUND",
                    f"{text}: no baseline run (or no step {step} in it)",
                    "guard the step with when: has_baseline, or run once with baseline: last",
                )
            if "items" in rec:
                values = [_record_value(r, ref.path[1:], text) for r in rec["items"]]
                return values
            return _record_value(rec, ref.path[1:], text)
        states = sorted(
            (s for s in self.states.values() if s.node.base == ref.root and s.node.k == node.k),
            key=lambda s: s.node.index or 0,
        )
        if not states:
            raise CadError("E_REF_NOT_FOUND", f"{text}: no step {ref.root}", "reference a step of the pipeline")
        step = self.p.steps[ref.root]
        if step.foreach and ref.index is None:
            return [_state_value(s, ref.path, text) for s in states]
        if ref.index is not None:
            if not step.foreach or not 0 <= ref.index < len(states):
                raise CadError(
                    "E_REF_NOT_FOUND",
                    f"{text}: step {ref.root} has no item {ref.index}",
                    "index foreach items from 0",
                )
            return _state_value(states[ref.index], ref.path, text)
        return _state_value(states[0], ref.path, text)

    # -- running --------------------------------------------------------------------------------------------------
    def run(self) -> RunOutcome:
        nodes = self.plan()
        chosen = select(nodes, self.only, self.from_step)
        self.states: dict[str, NodeState] = {n.id: NodeState(n) for n in nodes}
        for nid, st in self.states.items():
            if nid not in chosen:
                st.status, st.summary = "skipped", "not selected (only / from_step)"
        if self.dry_run:
            from cad_for_ai.core.execute import pipeline_defaults

            with pipeline_defaults(self.p.defaults):
                self._dry(nodes, chosen)
        else:
            self._schedule([n for n in nodes if n.id in chosen])
        return self._outcome()

    def _dry(self, nodes: Sequence[Node], chosen: set[str]) -> None:
        for node in nodes:
            st = self.states[node.id]
            if node.id not in chosen:
                continue
            st.status = "planned"
            st.summary = node.step.op
            if any(self.states[d].env is None for d in node.deps):
                st.cached = None
                continue
            try:
                params = self.params(node)
            except CadError:
                st.cached = None
                continue
            found = calls.probe(self.ctx, node.step.op, params, step_id=node.base)
            if found is None:
                st.cached = None
            elif found:
                st.cached = True
                self._absorb(st, found)
                st.status = "planned"
            else:
                st.cached = False

    def params(self, node: Node) -> dict[str, Any]:
        env = self.expr_env(node)
        params = refs.resolve_value(
            node.step.params,
            lambda text: self.dollar(node, text),
            lambda src, unit: self._evaluate(src, env, unit),
            declared=True,
        )
        _need_results(node.step, params)
        if node.step.save:
            name = node.step.save
            if node.index is not None:
                name += f"-{node.index}"
            if node.k is not None:
                name += f"-{node.k}"
            params["save_as"] = name
        return dict(params)

    def _schedule(self, todo: list[Node]) -> None:
        import contextvars
        from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

        from cad_for_ai.core.execute import pipeline_defaults

        total = len(todo)
        pending = {n.id: n for n in todo}
        running: dict[Any, str] = {}
        done = 0
        base = contextvars.copy_context()

        def task(node: Node) -> None:
            with pipeline_defaults(self.p.defaults):
                self._run_node(node)

        with ThreadPoolExecutor(max_workers=max(1, self.workers), thread_name_prefix="cadforai-run") as pool:
            try:
                while pending or running:
                    ready = [
                        n
                        for n in pending.values()
                        if all(self.states[d].status not in ("pending", "running") for d in n.deps)
                    ]
                    ready.sort(key=lambda n: (-n.priority, n.id))
                    for node in ready:
                        st = self.states[node.id]
                        reason = self._blocked(node)
                        if reason is not None:
                            del pending[node.id]
                            st.status, st.summary = "skipped", reason
                            done += 1
                            continue
                        if len(running) >= self.workers:
                            break
                        del pending[node.id]
                        st.status = "running"
                        running[pool.submit(base.copy().run, task, node)] = node.id
                    if not running:
                        if pending and not any(
                            all(self.states[d].status not in ("pending", "running") for d in n.deps)
                            for n in pending.values()
                        ):  # pragma: no cover - validation rejects cycles
                            for nid in list(pending):
                                self.states[nid].status, self.states[nid].summary = "skipped", "unreachable"
                                del pending[nid]
                        continue
                    finished, _ = wait(list(running), timeout=0.1, return_when=FIRST_COMPLETED)
                    for fut in finished:
                        nid = running.pop(fut)
                        fut.result()
                        done += 1
                        self.ctx.progress(done / max(1, total), f"{done}/{total} {nid}")
                    if not finished:
                        self.ctx.check_cancel()
            except BaseException:
                for fut in running:
                    fut.cancel()
                raise

    def _blocked(self, node: Node) -> str | None:
        if self.stop is not None:
            return f"stopped: {self.stop} failed (continue: false)"
        for dep in node.deps:
            st = self.states[dep]
            if st.status in ("error", "skipped"):
                return f"skipped: {dep} {'errored' if st.status == 'error' else 'was skipped'}"
        return None

    def _run_node(self, node: Node) -> None:
        st = self.states[node.id]
        t0 = time.perf_counter()
        try:
            self._run_node_inner(node, st)
        except CadError as err:
            self._error(st, err.code, err.msg, err)
        st.ms = round((time.perf_counter() - t0) * 1000)
        if st.status in ("fail", "error") and not node.step.cont:
            with self.lock:
                if self.stop is None:
                    self.stop = node.id

    def _error(self, st: NodeState, code: str, msg: str, err: Any = None) -> None:
        st.status = "error"
        st.summary = _one_line(f"{code}: {msg}")
        entry: dict[str, Any] = {"step": st.node.id, "error": code, "msg": _one_line(msg, _ERROR_CHARS)}
        for key in ("fix", "param", "did_you_mean", "retry"):
            value = getattr(err, key, None) if err is not None else None
            if value:
                entry[key] = list(value) if key == "did_you_mean" else value
        st.failed.append(entry)

    def _run_node_inner(self, node: Node, st: NodeState) -> None:
        from cad_for_ai.lib.intent.compile import failed_step

        step = node.step
        if step.when:
            env = self.expr_env(node, judged=True)
            if not self._evaluate(step.when, env):
                st.status, st.summary = "skipped", f"skipped: when {step.when} is false"
                return
        params = self.params(node)
        repeat = max(1, int(step.repeat or 1))
        cache = self.cache and repeat == 1
        envelope = None
        for _ in range(max(0, int(step.retries)) + 1):
            envelope = calls.call_op(
                self.ctx, step.op, params, step_id=node.base, timeout_s=step.timeout_s, cache=cache
            )
            if envelope.ok:
                break
        assert envelope is not None
        if not envelope.ok:
            err = envelope.error
            self._error(st, err.code if err else "E_INTERNAL", err.msg if err else "failed", err)
            self._keep_critical(st, envelope.warn)
            st.rid = envelope.id
            return
        full = dict(envelope.full or json.loads(envelope.to_json("full")))
        if repeat > 1:
            digests = [_output_digest(full, self.ws)]
            for _ in range(repeat - 1):
                again = calls.call_op(
                    self.ctx, step.op, params, step_id=node.base, timeout_s=step.timeout_s, cache=False
                )
                if not again.ok:
                    err = again.error
                    self._error(st, err.code if err else "E_INTERNAL", err.msg if err else "failed", err)
                    return
                digests.append(_output_digest(dict(again.full or {}), self.ws))
            st.deterministic = len(set(digests)) == 1
            if not st.deterministic:
                msg = f"{node.id}: {step.op} gave {len(set(digests))} different outputs in {repeat} runs"
                st.warnings.append({"code": "W_NONDETERMINISTIC", "msg": msg})
        self._absorb(st, full)
        st.plain = tuple((full.get("meta") or {}).get("read") or ())
        st.made = self._made(node, params, full)
        own = full.get("verdict")
        st.status = {"fail": "fail", "incomplete": "incomplete", "warn": "warn"}.get(str(own), "ok")
        st.judged, st.held = int(own in ("pass", "warn", "fail")), int(own == "pass")
        entry = {"step": node.id, "verdict": own, "summary": st.summary}
        inner = failed_step(full) or failed_step(envelope.result)
        if inner is not None:
            entry["inner"] = inner
        if full.get("verdict") == "fail":
            st.failed.append(entry)
        elif inner is not None:
            st.hidden.append(entry)
        self._assert(node, st, full)

    def _made(self, node: Node, params: Mapping[str, Any], full: Mapping[str, Any]) -> Made | None:
        """What a step has saved and what it was made from; None when it saved no version of a name."""
        from cad_for_ai.core.ctx import default_name, derives_kind

        roles = {role: ref for role, ref in (full.get("models") or {}).items() if VERSION_RE.fullmatch(str(ref))}
        if not roles:
            return None
        plain = self.states[node.id].plain
        spec, main = self.spec(node.step.op), roles.pop("out", None)
        given, source, edits = params.get(spec.main_input), None, False
        if main is not None and isinstance(given, str) and not spec.derived(params):
            source = next(whole_models(given, plain), None)
            edits = main.partition("@")[0] == default_name(node.step.op, node.base, None, given, "out")
            if source is not None and derives_kind(self._version(source, "kind"), self._version(main, "kind")):
                source, edits = None, False
        models = (*([main] if main is not None else []), *roles.values())
        read = frozenset(whole_models(params, plain))
        if main is None:
            shows = all(role.startswith("zone") for role in roles)
        else:  # what two variants have in common has the cuts of both: under the name of the part it is the part
            shows = spec.derived(params) and main.partition("@")[0] not in {ref.partition("@")[0] for ref in read}
        if shows or self._version(models[0], "kind") not in _HOLDS_PARTS:
            read = frozenset(ref for ref in read if self._version(ref, "kind") not in _HOLDS_PARTS)
        return Made(node.id, models, read, source, edits)

    def _called_like_steps(self, states: Sequence[NodeState]) -> Iterator[dict[str, Any]]:
        """W_VERSION_RACE for a step that has read a model by the id of another step, but not what that one has made: it
        has changed a model and saved it under the name of this one. The model is of an earlier run, as a rule."""
        made = {ref for s in states if s.made is not None for ref in s.made.models}
        for st in states:
            for ref in st.plain:
                name = ref.partition("@")[0]
                step = self.p.steps.get(name)
                maker = next((s.made for s in states if s.node.base == name and s.node.k == st.node.k), None)
                if step is None or maker is None or name == st.node.base or ref in made or ref in maker.read:
                    continue
                if step.save is None and maker.models[0].partition("@")[0] != name:
                    msg = (
                        f"{st.node.id} has read {ref}, which no step of this run has made: the step {name} has saved "
                        f"{maker.models[0]}. Write ${name} for that, or give it the name with save: {name}"
                    )
                    yield {"code": "W_VERSION_RACE", "msg": msg, "step": st.node.id}

    def _version(self, ref: str, what: str) -> str:
        """The "hash" or "kind" of a model version; the ref itself when it cannot be found any more."""
        with contextlib.suppress(CadError), recording(None):  # looking it up is no part of the answer
            return str(getattr(self.ws.resolve(ref), what))
        return ref

    def _keep_critical(self, st: NodeState, warnings: Sequence[Any]) -> None:
        from cad_for_ai.core.errors import code_info

        for w in warnings:
            info = code_info(str(w.get("code"))) if isinstance(w, Mapping) else None
            if info is not None and info.critical and not w.get("resolved"):
                st.notes.append({"code": info.code, "msg": str(w.get("msg") or "")})

    def _absorb(self, st: NodeState, full: Mapping[str, Any]) -> None:
        from cad_for_ai.core.check_files import as_judged
        from cad_for_ai.lib.intent.compile import result_env

        self._keep_critical(st, full.get("warn") or ())
        st.method = str(full.get("method") or "") or None
        st.env = result_env(full)
        st.env["id"] = full.get("id")
        st.said = as_judged(st.env)
        st.rid = str(full.get("id") or "") or None
        models = full.get("models") or {}
        st.primary = models.get("out") if isinstance(models, Mapping) and models.get("out") else st.rid
        meta = full.get("meta") or {}
        if st.cached is None:
            st.cached = bool(meta.get("cached")) if isinstance(meta, Mapping) else False
        st.summary = _one_line(st.said["summary"])

    def _assert(self, node: Node, st: NodeState, full: Mapping[str, Any]) -> None:
        if not node.step.asserts:
            return
        from cad_for_ai.lib.intent.compile import assess, worst_status

        env = dict(st.said or {})
        env.update(self.expr_env(node, judged=True))
        env["deterministic"] = True if st.deterministic is None else st.deterministic
        statuses = []
        for src in node.step.asserts:
            out = assess(src, env, accuracy=full.get("accuracy") or {}, near_policy="warn", sev="fail")
            statuses.append(out.status)
            st.judged += 1
            st.held += out.status == "pass"
            if out.status != "pass":
                suffix = f"_{out.unit}" if out.unit else ""  # unit-suffixed keys keep the unit's precision (4.2)
                entry: dict[str, Any] = {"step": node.id, "assert": src, f"lhs{suffix}": _jsonable(out.value)}
                entry[f"rhs{suffix}"] = _jsonable(out.limit)
                if out.status != "fail":
                    entry["status"] = out.status
                if out.error:
                    entry["error"] = _one_line(out.error, _ERROR_CHARS)
                st.failed.append(entry)
        worst = worst_status(statuses)
        if worst == "fail":
            st.status = "fail"
        elif worst in ("near", "warn") and st.status == "ok":
            st.status = "warn"

    # -- outcome --------------------------------------------------------------------------------------------------
    def _outcome(self) -> RunOutcome:
        states = list(self.states.values())
        failed = [f for s in states for f in s.failed]
        warnings = [w for s in states for w in s.warnings]
        verdict = None if self.dry_run else _run_verdict(states)
        outputs = {} if self.dry_run else self._outputs()
        warnings += self.out_warnings
        made = [s.made for s in states if s.made is not None]
        for w in [*left_out(made, lambda ref: self._version(ref, "hash")), *self._called_like_steps(states)]:
            warnings.append(w)
            self.states[w["step"]].notes.append(w)  # for those who sum up many runs (critical_warnings)
        compared = None
        if self.baseline_run is not None and not self.dry_run:
            compared = baselines.compare(self.baseline_run, {s.node.id: s.record() for s in states})
        return RunOutcome(
            rid=str(self.ctx.rid or ""),
            name=self.p.name,
            verdict=verdict,
            states=states,
            failed=failed,
            outputs=outputs,
            vs_baseline=compared,
            baseline=self.baseline_id,
            dry_run=self.dry_run,
            warnings=warnings,
            hidden=[f for s in states for f in s.hidden],
        )

    def _resolve_out(self, key: str, value: Any, k: int | None) -> Any:
        node = Node(id="outputs", step=Step(id="outputs", op=""), k=k, vars=dict(self.vars))
        try:
            return refs.resolve_value(
                value,
                lambda t: self.dollar(node, t),
                lambda s, unit: self._evaluate(s, self.expr_env(node), unit),
                refs.unit_of(key),
            )
        except CadError as err:
            where = f"outputs.{key}" + (f"@{k}" if k is not None else "")
            text = _one_line(f"{where} is null: {err.msg}", _ERROR_CHARS)
            self.out_warnings.append({"code": "W_OUTPUT_UNRESOLVED", "msg": text})
            return None

    def _outputs(self) -> dict[str, Any]:
        if not self.p.outputs:
            return {}
        ks = sorted({s.node.k for s in self.states.values()}, key=lambda k: -1 if k is None else k)
        out: dict[str, Any] = {}
        for key, value in self.p.outputs.items():
            values = [self._resolve_out(str(key), value, k) for k in ks]
            out[key] = values[0] if len(values) == 1 else values
        return out


def _need_results(step: Step, params: Mapping[str, Any]) -> None:
    """null in a call means "not given". A step result that is null is a missing measurement: where the parameter
    takes no null, going on with the default would hide that."""
    from cad_for_ai.core.registry import active
    from cad_for_ai.core.schema import _typed_params

    def measured(text: Any) -> bool:
        if not isinstance(text, str) or not text.startswith(("$", "=")):
            return False
        return text.startswith("=") or refs.parse_dollar(text).step is not None

    null = [name for name, text in step.params.items() if params.get(name) is None and measured(text)]
    if not null:
        return
    for p in _typed_params(active().get(step.op))[0] or ():
        if p.name in null and not p.node.allows_none():
            raise CadError(
                "E_PARAM_TYPE",
                f"{p.name}: {step.params[p.name]} is null, there is no such measurement",
                f"check the step it comes from, or pass a value for {p.name}",
                param=p.name,
            )


def _record_env(rec: Mapping[str, Any]) -> dict[str, Any]:
    env = {
        "data": dict(rec.get("data") or {}),
        "models": dict(rec.get("models") or {}),
        "files": dict(rec.get("files") or {}),
        "verdict": rec.get("verdict"),
        "summary": rec.get("summary"),
        "id": rec.get("result"),
        "ok": rec.get("status") not in ("error",),
    }
    return env


def _record_value(rec: Mapping[str, Any], path: tuple[str | int, ...], text: str) -> Any:
    env = _record_env(rec)
    if not path:
        return env["models"].get("out") or env["id"]
    return refs.get_path(env, path, text)


def _state_value(st: NodeState, path: tuple[str | int, ...], text: str) -> Any:
    if st.env is None:
        raise CadError(
            "E_REF_NOT_FOUND",
            f"{text}: step {st.node.id} has no result ({st.status})",
            "check the step it references",
        )
    if not path:
        return st.primary
    return refs.get_path(st.env, path, text)


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value][:12]
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in list(value.items())[:12]}
    return str(value)[:80]


def _output_digest(full: Mapping[str, Any], ws: Any) -> str:
    """The digest repeat compares: data, model refs and the content of produced files."""
    from cad_for_ai.core.cache import file_digest

    files: dict[str, str] = {}
    for role, rel in (full.get("files") or {}).items():
        path = Path(ws.root) / str(rel)
        try:
            files[str(role)] = file_digest(path) if path.is_file() else str(rel)
        except OSError:
            files[str(role)] = str(rel)
    payload = {"data": full.get("data") or {}, "models": full.get("models") or {}, "files": files}
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run_pipeline(
    ctx: Ctx,
    pipeline: Pipeline,
    *,
    vars_override: Mapping[str, Any] | None = None,
    only: Sequence[str] | None = None,
    from_step: str | None = None,
    baseline: str | None = None,
    dry_run: bool = False,
    workers: int | None = None,
    inputs: Mapping[str, Any] | None = None,
    record: bool = True,
) -> RunOutcome:
    """Plan, execute and (unless dry_run or record=False) record one run of `pipeline` (see the module
    docstring); the run id is the call's result id."""
    engine = _Engine(
        ctx,
        pipeline,
        vars_override=vars_override,
        only=only,
        from_step=from_step,
        baseline_setting=baseline,
        dry_run=dry_run,
        workers=workers,
        inputs=inputs,
    )
    outcome = engine.run()
    if record and not dry_run and outcome.rid:
        run = {
            "cadforai": 1,
            "id": outcome.rid,
            "name": pipeline.name,
            "source": pipeline.source,
            "vars": engine.vars,
            "matrix": pipeline.matrix,
            "baseline": outcome.baseline,
            "verdict": outcome.verdict,
            "time": round(time.time(), 3),
            "steps": {s.node.id: s.record() for s in outcome.states},
            "outputs": outcome.outputs,
            "failed": outcome.failed,
        }
        path = ctx.workspace.store_run(outcome.rid, json.loads(json.dumps(run, default=str)))
        outcome.record_path = ctx.workspace.rel(path)
    return outcome
