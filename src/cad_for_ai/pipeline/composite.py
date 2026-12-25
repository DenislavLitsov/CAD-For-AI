"""Composite ops (section 7.5): *.cadforai.json|yaml|yml files with an `op:` header become ops through the op loader
this module registers with register_op_loader when it is imported (ops/design/run.py imports it, so the cold
manifest walk records the loader and the plugin loader finds it in a fresh process).

A composite is a pipeline with `op: {name: x.<plugin>.<op>, version, summary}`, `inputs:` (name -> {type: ref|float|
int|str|bool|list|dict, kinds, unit, default, doc}) and `returns:` (metric -> {from: $ref, unit, doc}). It becomes an
OpSpec of origin composite:<path>#<sha8> (the loader's loading_origin) whose code digest is the file's sha256; its
params come from `inputs` (unit-suffixed names with their Unit, refs with their kinds), its metrics from `returns`.
The body runs the steps like design.run (pipeline.execute, runs_in main, not cached itself: its steps are) with
`$inputs.<name>` bound to the call's params, and returns the resolved `returns`; verdict and check row are the run's.
"""

from __future__ import annotations

import hashlib
import inspect
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any, Optional

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import register_op_loader
from cad_for_ai.core.op import Metric, OpSpec, build_spec
from cad_for_ai.core.types import Ref, Unit
from cad_for_ai.pipeline import schema as _schema  # noqa: F401 - registers pipeline-1, composite-1, ...

__all__ = ["PATTERNS", "load_composite", "spec_from_document"]

PATTERNS = ("*.cadforai.json", "*.cadforai.yaml", "*.cadforai.yml")
_TYPES: Mapping[str, Any] = {"float": float, "int": int, "str": str, "bool": bool, "list": list, "dict": dict}


def _annotation(name: str, spec: Mapping[str, Any]) -> Any:
    kind = str(spec.get("type"))
    if kind == "ref":
        kinds = tuple(str(k) for k in spec.get("kinds") or ("any",))
        ann: Any = Annotated[str, Ref(kinds)]
    elif kind == "float" and spec.get("unit"):
        ann = Annotated[float, Unit(str(spec["unit"]))]
    else:
        ann = _TYPES.get(kind, str)
    if "default" in spec and spec["default"] is None:
        ann = Optional[ann]  # noqa: UP045 - a runtime typing object, not an annotation string
    return ann


def _function(doc: str, inputs: Mapping[str, Mapping[str, Any]], body: Any) -> Any:
    params = [inspect.Parameter("ctx", inspect.Parameter.POSITIONAL_OR_KEYWORD)]
    annotations: dict[str, Any] = {}
    for name, spec in inputs.items():
        ann = _annotation(name, spec)
        default = spec.get("default", inspect.Parameter.empty)
        params.append(inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY, default=default, annotation=ann))
        annotations[name] = ann

    def composite_op(ctx: Any, **kwargs: Any) -> Any:
        return body(ctx, kwargs)

    composite_op.__signature__ = inspect.Signature(params)  # type: ignore[attr-defined]
    composite_op.__annotations__ = annotations
    composite_op.__doc__ = doc
    composite_op.__module__ = __name__
    return composite_op


def _docstring(header: Mapping[str, Any], inputs: Mapping[str, Mapping[str, Any]], path: Path) -> str:
    summary = str(header.get("summary") or f"Composite op from {path.name}").strip()
    lines = [summary, "", "Args:"]
    for name, spec in inputs.items():
        text = str(spec.get("doc") or f"input {name} ({spec.get('type')})")
        lines.append(f"    {name}: {' '.join(text.split())}")
    if not inputs:
        lines = [summary]
    return "\n".join(lines) + "\n"


def spec_from_document(raw: Mapping[str, Any], path: Path, data: bytes) -> OpSpec:
    """The OpSpec of a parsed composite document (validated as composite-1 and as a pipeline)."""
    from cad_for_ai.pipeline.validate import build_pipeline, raise_problems

    source = f"composite:{path.name}"
    pipeline = build_pipeline(raw, source=source, composite=True)
    header = pipeline.op or {}
    name = str(header.get("name", ""))
    returns: dict[str, Metric] = {}
    problems = []
    for key, spec in pipeline.returns.items():
        # Use the same resolver as design.run, including foreach, matrix and unavailable step results.
        # A return must reference evidence, even though ordinary pipeline outputs also accept literals.
        if not spec["from"].startswith("$"):
            problems.append(f"returns.{key}.from: expected a $ reference")
        pipeline.outputs[key] = spec["from"]
        unit = str(spec.get("unit") or "")
        if not unit:
            from cad_for_ai.core.units import suffix_of

            unit = suffix_of(key) or "factor"
        returns[key] = Metric(unit, str(spec.get("doc") or f"from {spec.get('from')}"))
    raise_problems(problems, source)
    digest = hashlib.sha256(data).hexdigest()

    def body(ctx: Any, kwargs: Mapping[str, Any]) -> Any:
        return _run(ctx, pipeline, kwargs)

    func = _function(_docstring(header, pipeline.inputs, path), pipeline.inputs, body)
    return build_spec(
        func,
        name,
        version=str(header.get("version", "0.1.0")),
        returns=returns,
        errors=("W_OUTPUT_UNRESOLVED",),
        cost="heavy",
        cacheable=False,
        runs_in="main",
        stability=str(header.get("stability") or "experimental"),  # type: ignore[arg-type]
        keywords=tuple(str(k) for k in header.get("keywords") or ()),
        domain="plugins",
        digest=digest,
        module=__name__,
    )


def _run(ctx: Any, pipeline: Any, kwargs: Mapping[str, Any]) -> Any:
    from cad_for_ai.core.result import Result
    from cad_for_ai.lib.intent.compile import least_exact
    from cad_for_ai.pipeline.execute import checks_passed, critical_warnings, run_pipeline

    outcome = run_pipeline(ctx, pipeline, inputs=kwargs, record=False)
    data = {key: outcome.outputs[key] for key in pipeline.returns}
    for w in [*outcome.warnings, *critical_warnings(outcome.states, told=outcome.warnings)]:
        ctx.warn(str(w.get("code")), str(w.get("msg")))
    summary = None
    if outcome.failed:
        summary = outcome.summary()
    method = least_exact([s.method for s in outcome.states])
    return Result(
        data=data,
        checks=checks_passed(outcome.held, outcome.judged, "fail" if outcome.verdict == "fail" else "warn"),
        verdict=outcome.verdict,  # type: ignore[arg-type]
        summary=summary,
        method=method,
        raw={"failed": [*outcome.failed, *outcome.hidden]},  # its metrics do not tell which step has failed
    )


def load_composite(path: Path) -> OpSpec:
    """The op loader: read a composite file and build its OpSpec (E_PIPELINE_INVALID listing every problem)."""
    from cad_for_ai.pipeline.load import read_document
    from cad_for_ai.pipeline.validate import raise_problems

    data = Path(path).read_bytes()
    raw, problems = read_document(Path(path), Path(path).name)
    raise_problems(problems, Path(path).name)
    if not isinstance(raw, Mapping) or "op" not in raw:
        raise CadError("E_PIPELINE_INVALID", f"{Path(path).name}: a composite op needs an op: header", "add op:")
    return spec_from_document(raw, Path(path), data)


for _pattern in PATTERNS:
    register_op_loader(_pattern, load_composite)
