"""Section 7.6 on every registered built-in op (the generic suite run after the merge): the spec and schema areas
on every op and reserved contract, and the run, geometry, errors and accept areas on every op that runs here
(reserved contracts excluded; ops needing a missing extra or tool skipped). Ops are collected from a fresh
manifest, so ops that land later are checked by the next run."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.op import acceptance
from cad_for_ai.core.schema import analyze, sig_line
from cad_for_ai.kernel.sketch import ENTITY_FIELDS
from cad_for_ai.kernel.toolpath import COLUMN_DTYPES
from cad_for_ai.plugins import contract
from cad_for_ai.testing.contract import (
    assert_errors,
    assert_no_problems,
    assert_schema,
    assert_spec,
    broken_modules,
    op_names,
    provider_names,
)

ROOT = Path(__file__).resolve().parents[2]
ALL = op_names(planned=True)
RUNNABLE = op_names()
ERROR_DRAWS = 10  # hypothesis draws per op in the generic suite (plugin test uses 20)


def test_every_op_module_imports() -> None:
    """No module under cad_for_ai.ops fails to import (a broken module hides all its ops)."""
    assert broken_modules() == {}


@pytest.mark.parametrize("name", ALL)
def test_spec(name: str) -> None:
    """Name, namespace, semver, summary, documented and unit-suffixed params, reserved names, None defaults,
    returns, examples, registered codes (declared and literal), validated_by ids, interface cases."""
    assert_spec(name, root=ROOT)


@pytest.mark.parametrize("name", ALL)
def test_schema(name: str) -> None:
    """Valid JSON Schema 2020-12, examples validate, describe builds, signature line within budget."""
    assert_schema(name)


def test_the_short_signature_shows_every_required_parameter() -> None:
    """A search result gives this line alone. A long list of returned values must not push a parameter out of it that
    the call cannot do without."""
    hidden = {}
    for name in ALL:
        spec = contract.spec_of(name)
        line = sig_line(spec).split(" -> ")[0]
        if missing := [p.name for p in analyze(spec.func).params if p.required and p.name not in line]:
            hidden[name] = missing
    assert hidden == {}


def _spec(name: str) -> Any:
    spec = contract.spec_of(name)
    missing = contract._missing_requirement(spec)
    if missing:
        pytest.skip(f"{name} needs {missing}")
    return spec


# The columns of toolpaths beside those of kernel.toolpath. model.transform moves places, turns the centres of arcs and
# leaves the rest as it is.
PATH_COLUMNS = {*COLUMN_DTYPES, "arc", "i_mm", "j_mm", "sweep_rad", "spindle", "slicer_width_mm"}


def _strangers(records: list[Any]) -> tuple[set[str], set[str]]:
    """(fields of drawn entities, columns of toolpaths) in the models of the runs that model.transform does not know."""
    models = [r.env.model(role) for r in records if r.env is not None and r.env.ok for role in r.env.models]
    layers = [m.entities for m in models if m.kind == "sketch"]
    layers += [entities for m in models if m.kind == "flat" for entities in m.layers.values()]
    fields = {field for entities in layers for entity in entities for field in entity}
    columns = {column for m in models if m.kind == "toolpath" for column in m.cols}
    return fields - set(ENTITY_FIELDS), columns - PATH_COLUMNS


@pytest.mark.parametrize("name", RUNNABLE)
def test_run_and_geometry(name: str, ws: Any) -> None:
    """Every example runs twice in-process: within its cost class, no output on file descriptor 1, writes only in
    the workspace or temp dirs, threads within ctx.cpus, declared metrics, JSON-safe, envelope <= 600 tokens,
    summary <= 160 ASCII chars, expect within tolerance, identical envelopes; produced models are valid. Sketches,
    drawings and toolpaths have only fields that model.transform knows, so that none stays behind when they move."""
    spec = _spec(name)
    records: list[Any] = []
    problems = contract.check_run(spec, workspace=Path(ws.root), records=records)
    problems += contract.check_geometry(spec, records, workspace=Path(ws.root))
    assert_no_problems(problems, what=name)
    assert _strangers(records) == (set(), set()), "say in ENTITY_FIELDS, or here, what a move does to the new field"


@pytest.mark.parametrize("name", RUNNABLE)
def test_errors(name: str, ws: Any) -> None:
    """Bad inputs give a registered error code with a fix: never a raw exception or a silently empty result."""
    _spec(name)
    assert_errors(name, workspace=Path(ws.root), max_examples=ERROR_DRAWS)


@pytest.mark.parametrize("name", sorted(set(provider_names()) | {name for name in RUNNABLE if acceptance(name)}))
def test_accept(name: str, ws: Any) -> None:
    """Exercise each original case independently of the public examples, including built-in implementations."""
    spec = _spec(name)
    if not spec.implements:
        assert spec.func.__cadforai_acceptance__ == acceptance(name)
    assert_no_problems(contract.check_accept(spec, workspace=Path(ws.root)), what=name)
