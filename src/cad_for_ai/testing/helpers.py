"""Test helpers (section 12.2) for this repository's tests and for plugin authors: in-process calls, approximate
comparisons, fixtures, polygon-exact formulas, and stand-ins for other packages' ops, profiles and tables.

A package never calls another package's real ops in its unit or acceptance tests: it stubs them with `stub_op` and
uses `profile` and `table` for data it does not own. pytest is imported inside the functions that need it.
`call` and `envelope` run in-process, also ops of cost "heavy". `fake_ops()` registers the core's own fake ops
(x.coretest.*) for the duration of a block; `case_context(case)` is the hook a regression runner enters around
each case (it activates the fake ops for R-core-0004 and R-core-0005).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.profiles import Profile
from cad_for_ai.core.types import Length

if TYPE_CHECKING:
    from cad_for_ai.core.result import Check, Result
    from cad_for_ai.core.types import Detail
    from cad_for_ai.kernel.model import Model

__all__ = [
    "FAKE_OP_PREFIX",
    "PolygonFormulas",
    "approx",
    "call",
    "case_context",
    "envelope",
    "fake_ops",
    "fixture_model",
    "polygon",
    "profile",
    "stub_op",
    "table",
]


@dataclass(frozen=True)
class PolygonFormulas:
    """Polygon-exact formulas for a regular n-gon inscribed in a circle of radius r (vertices on the circle, as
    manifold3d and the mesh fixtures tessellate): area n/2 r^2 sin(2 pi/n), perimeter 2 n r sin(pi/n)."""

    n: int

    def area_mm2(self, r: float) -> float:
        """n/2 r^2 sin(2 pi / n)."""
        return self.n / 2.0 * r * r * math.sin(2.0 * math.pi / self.n)

    def perimeter_mm(self, r: float) -> float:
        """2 n r sin(pi / n)."""
        return 2.0 * self.n * r * math.sin(math.pi / self.n)

    def cylinder_mm3(self, r: float, h: float) -> float:
        """The volume of the n-gon prism: area_mm2(r) x h."""
        return self.area_mm2(r) * h


def call(op: str, /, **params: Any) -> Result:
    """Run an op in-process through core.execute (section 12.2: also ops of cost "heavy", so Result.raw and the
    produced Model objects stay available and no worker process starts); raises CadError when the envelope is not
    ok."""
    from cad_for_ai.core.execute import execute, in_process

    with in_process():
        return execute(op, params).unwrap()


def envelope(op: str, /, detail: Detail = "normal", **params: Any) -> dict[str, Any]:
    """Run an op in-process (also heavy ops) and return its rendered envelope as a dict (what the CLI would print)."""
    from cad_for_ai.core.execute import CallOptions, execute, in_process

    with in_process():
        env = execute(op, params, CallOptions(detail=detail))
    return json.loads(env.to_json(detail))


def approx(value: float, rel: float = 1e-9, abs: float = 0.0) -> Any:
    """pytest.approx with the repository's default relative tolerance (tolerances come from declared accuracy)."""
    import pytest

    return pytest.approx(value, rel=rel, abs=abs)


def fixture_model(name: str, **params: Any) -> tuple[Model, Mapping[str, float]]:
    """(model, exact properties) of fixture `name` (kernel.fixtures.get_fixture)."""
    from cad_for_ai.kernel.fixtures import get_fixture

    return get_fixture(name, **params)


def polygon(n: int) -> PolygonFormulas:
    """Polygon-exact formulas of the regular n-gon: area_mm2(r), perimeter_mm(r), cylinder_mm3(r, h)."""
    if not isinstance(n, int) or isinstance(n, bool) or n < 3:
        raise ValueError(f"a polygon needs n >= 3 sides, got {n!r}")
    return PolygonFormulas(n)


def _stub_spec(name: str, real: Any, func: Callable[..., Any], returns: Mapping[str, Any] | None) -> Any:
    from cad_for_ai.core import taxonomy
    from cad_for_ai.core.op import Metric, OpSpec
    from cad_for_ai.core.units import suffix_of

    if real is not None:
        declared = real.returns
    else:
        declared = MappingProxyType(
            {key: Metric(unit=suffix_of(key) or "count", doc="stub metric") for key in (returns or {})}
        )
    schema = (
        real.params_schema if real is not None else MappingProxyType({"type": "object", "additionalProperties": True})
    )
    ns = name.split(".")[0]
    row = taxonomy.BY_NAMESPACE.get(ns)
    return OpSpec(
        name=name,
        version=real.version if real is not None else "1.0.0",
        func=func,
        summary=f"stub of {name}",
        doc=f"Stub of {name} (testing.stub_op).",
        params_schema=schema,
        returns=declared,
        accepts=real.accepts if real is not None else (),
        produces=real.produces if real is not None else None,
        requires=(),
        cost="instant",
        threads=1,
        mem_mb=1,
        deterministic=True,
        cacheable=False,
        runs_in="main",
        stability="experimental",
        validated_by=(),
        errors=(),
        findings=(),
        examples=(),
        implements=None,
        aliases=(),
        keywords=(),
        deprecated=None,
        exclusive=real.exclusive if real is not None else (),
        domain=real.domain if real is not None else (row.domain if row is not None else taxonomy.PLUGIN_DOMAIN),
        origin="stub",
        code_digest=hashlib.sha256(f"stub:{name}".encode()).hexdigest(),
        module=__name__,
        edits=real.edits if real is not None else None,
        derives=real.derives if real is not None else None,
        derives_when=real.derives_when if real is not None else None,
    )


@contextmanager
def stub_op(
    name: str,
    *,
    returns: Mapping[str, Any] | None = None,
    fn: Callable[..., Any] | None = None,
    models: Mapping[str, Any] | None = None,
    checks: Sequence[Check] = (),
) -> Iterator[list[dict[str, Any]]]:
    """Register a temporary op (replacing a real one for the duration) that answers ctx.call(name, ...) with
    `returns` (metrics), `models` and `checks`, or with fn(**params); yields the list of recorded calls; restores
    the registry.

    When a real op of that name exists, calls are coerced against its signature (units, defaults, enums) before the
    stub sees them; otherwise the stub accepts any parameters as given."""
    from cad_for_ai.core.registry import active
    from cad_for_ai.core.result import Result

    reg = active()
    try:
        real = reg.get(name)
    except CadError:
        real = None
    calls: list[dict[str, Any]] = []

    def stub(ctx: Any, **params: Any) -> Any:
        calls.append(dict(params))
        if fn is not None:
            out = fn(**params)
            if isinstance(out, Mapping):
                return Result(
                    data=dict(out),
                    models=dict(models or {}),
                    checks=[dataclasses.replace(c) for c in checks],
                )
            return out
        return Result(
            data=dict(returns or {}),
            models=dict(models or {}),
            checks=[dataclasses.replace(c) for c in checks],
        )

    stub.__cadforai_typed__ = real.func if real is not None else None  # type: ignore[attr-defined]
    spec = _stub_spec(name, real, stub, returns)
    reg._override(spec)
    try:
        yield calls
    finally:
        reg._restore()


@dataclass(frozen=True)
class _OverlayProfile(Profile):
    """A temporary profile from testing.profile; it reads keys exactly like a loaded profile (dotted keys such as
    "fit.pip_radial_mm" reach nested values)."""


def _deep_merge(base: Mapping[str, Any], over: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, Mapping) and isinstance(out.get(key), Mapping):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _base_profile(kind: str, parent: str) -> Mapping[str, Any]:
    from cad_for_ai.core.ctx import overlay_profile

    ref = parent if ":" in parent else f"{kind}:{parent}"
    found = overlay_profile(ref)
    if found is None:
        from cad_for_ai.core.profiles import load_profile

        found = load_profile(ref)
    return dict(found.data)


def _profile_problems(kind: str, data: Mapping[str, Any]) -> list[str]:
    """The problems of a test profile against its kind: the key types of profile-<kind>-1 and the required keys
    (dotted ones included), not a printer file's process keys. Unknown kinds raise E_PROFILE_NOT_FOUND."""
    from cad_for_ai.core import profiles

    return profiles.validate_profile(profiles.profile_kind(kind), data, process_keys=False)


@contextmanager
def profile(kind: str, id: str, data: Mapping[str, Any]) -> Iterator[str]:
    """A temporary profile "<kind>:<id>" visible to ctx.profile and load_profile, validated against the kind's
    schema; yields its ref.

    `inherits` is resolved against other temporary profiles first (then load_profile). The merged data is validated
    against the registered kind: the types of its declared keys (profile-<kind>-1) and its required keys, every
    problem in one E_PROFILE_INVALID; an unknown kind raises E_PROFILE_NOT_FOUND. The keys a printer profile file
    must have for its process (profiles.PROCESS_KEYS) are not required here, so a test passes only the keys the op
    reads. Keys read like a loaded profile's (profile["fit.pip_radial_mm"])."""
    from cad_for_ai.core.ctx import pop_overlay, push_profile

    if not isinstance(kind, str) or not kind or not isinstance(id, str) or not id:
        raise ValueError("profile kind and id must be non-empty strings")
    merged = dict(data)
    parent = merged.get("inherits")
    if isinstance(parent, str) and parent:
        merged = _deep_merge(_base_profile(kind, parent), merged)
    merged["kind"] = data.get("kind", kind)
    merged["id"] = data.get("id", id)  # never the parent's id
    problems = _profile_problems(kind, merged)
    if problems:
        raise CadError(
            "E_PROFILE_INVALID",
            f"profile {kind}:{id}: " + "; ".join(problems),
            f"fix the listed keys (types and required keys of the {kind} profile kind)",
        )
    text = json.dumps(merged, sort_keys=True, separators=(",", ":"), default=str)
    prof = _OverlayProfile(
        kind=kind,
        id=id,
        data=MappingProxyType(merged),
        source="test",
        path="",
        digest=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )
    ref = f"{kind}:{id}"
    push_profile(ref, prof)
    try:
        yield ref
    finally:
        pop_overlay("profile", ref)


@contextmanager
def table(name: str, data: Any) -> Iterator[str]:
    """A temporary data table visible to ctx.table and resources.load_json("std", name), validated against
    std-table-1 once its owner (WP-std) registers that schema; yields its name."""
    from cad_for_ai.core import schemas
    from cad_for_ai.core.ctx import pop_overlay, push_table

    if not isinstance(name, str) or not name:
        raise ValueError("table name must be a non-empty string")
    if "std-table-1" in schemas.schema_names():
        schemas.validate(data, "std-table-1", source=f"table {name}")
    push_table(name, data)
    try:
        yield name
    finally:
        pop_overlay("table", name)


def _import_missing(module: str = "cadforai_absent_optional_module") -> dict[str, Any]:
    """Import an optional module inside the op body (regression R-core-0004).

    Args:
        module: dotted name of the module to import.
    """
    import importlib

    importlib.import_module(module)
    return {"imported": True}


def _echo(value_mm: Length = 1.0, label: str = "") -> dict[str, Any]:
    """Return its inputs as metrics (a fake op for in-process tests).

    Args:
        value_mm: a length, echoed as length_mm.
        label: a string, echoed as label.
    """
    return {"length_mm": value_mm, "label": label}


@contextmanager
def fake_ops() -> Iterator[list[str]]:
    """Register the core's fake ops in the active registry for the duration of the block; yields their names.

    x.coretest.import_missing(module) imports `module` inside its body (an absent module gives E_DEP_MISSING
    naming it, regression R-core-0004); x.coretest.echo(value_mm, label) returns its inputs."""
    from cad_for_ai.core.op import Metric, build_spec
    from cad_for_ai.core.registry import active

    reg = active()
    specs = [
        build_spec(
            _import_missing,
            "x.coretest.import_missing",
            version="1.0.0",
            returns={"imported": Metric("bool", "the module imported")},
            cacheable=False,
            domain="plugins",
        ),
        build_spec(
            _echo,
            "x.coretest.echo",
            version="1.0.0",
            returns={"length_mm": Metric("mm", "the value_mm given"), "label": Metric("str", "the label given")},
            domain="plugins",
        ),
    ]
    for spec in specs:
        reg._override(spec)
    try:
        yield [spec.name for spec in specs]
    finally:
        for _ in specs:
            reg._restore()


FAKE_OP_PREFIX = "x.coretest."


@contextmanager
def case_context(case: Mapping[str, Any]) -> Iterator[None]:
    """What a regression case (tests/regression/cases/R-*.json) needs around its op call besides the registry; the
    generic regression runner enters it around every case:
    - the core's fake ops for cases of x.coretest.* ops (R-core-0004, R-core-0005);
    - "tools": {"<tool>": {"exe": ..., "args": [...]}}: a config overlay (core.config.overlay) for the call, so a
      case replays a recorded tool run through a stand-in program (core issue impl-slice/CS-1). "exe": "<python>"
      is this interpreter; an exe or arg naming an existing relative path becomes absolute (tools run in a
      temporary directory);
    - "env": {"NAME": "value"}: environment variables set for the call and restored after it."""
    with ExitStack() as stack:
        if str(case.get("op", "")).startswith(FAKE_OP_PREFIX):
            stack.enter_context(fake_ops())
        tools = case.get("tools")
        if isinstance(tools, Mapping) and tools:
            from cad_for_ai.core.config import overlay

            stack.enter_context(overlay({"tools": {str(k): _case_tool(v) for k, v in tools.items()}}))
        env = case.get("env")
        if isinstance(env, Mapping) and env:
            stack.enter_context(_case_env({str(k): str(v) for k, v in env.items()}))
        yield


def _case_tool(conf: Any) -> dict[str, Any]:
    """A case's tool config with "<python>" and relative paths resolved."""
    import sys

    out = dict(conf) if isinstance(conf, Mapping) else {}

    def resolved(text: Any) -> Any:
        if text == "<python>":
            return sys.executable
        if isinstance(text, str) and text and not Path(text).is_absolute() and Path(text).exists():
            return Path(text).resolve().as_posix()
        return text

    if "exe" in out:
        out["exe"] = resolved(out["exe"])
    if isinstance(out.get("args"), list):
        out["args"] = [resolved(a) for a in out["args"]]
    return out


@contextmanager
def _case_env(values: Mapping[str, str]) -> Iterator[None]:
    import os

    saved = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for k, old in saved.items():
            if old is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = old
