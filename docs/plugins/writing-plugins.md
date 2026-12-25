# Writing plugins

A plugin adds ops, readers, writers, fixtures, units, profile kinds or tools without touching the core. Its ops are
named `x.<plugin>.<op>`; built-in namespaces are reserved and entered only by implementing a declared interface
([interfaces](interfaces.md)).

## The 5-minute path

```
cadforai plugin new x.belt.length --kind calc   # cadforai_plugins/belt.py + test_belt.py
cadforai describe x.belt.length                 # signature built from the type hints
cadforai plugin test cadforai_plugins/belt.py   # contract kit + the plugin's tests (extra plugin-dev)
cadforai x.belt.length a_mm=3 b_mm=4           # unchanged calculator template, hypotenuse 5 mm
```

The generated calculator starts with a working right triangle. Replace its body, inputs, outputs and tests
for your calculation. The [complete belt recipe](../recipes/plugin_belt.md) shows a belt calculator,
a reserved interface provider and a rule pack. Its [belt.py](../../examples/plugin_belt/belt.py) accepts
`cadforai x.belt.length d_small_mm=20 d_large_mm=40 center_mm=100` and returns 295.249 mm.

`--kind`: `calc` (closed form), `measure` (reads a model), `check` (verdict, checks, findings), `build` (makes a
model), `format` (reader + writer), `tool` (wraps a program), `rules` (rule pack), `composite` (pipeline as an op).
The verdict comes from the `checks` you return. `Result(verdict=...)` can lower it to `warn`, `incomplete` or `fail`.
A `pass` without a check that has a limit is dropped, and the reply has no verdict.
`--implements NAME` pre-fills an installed [interface](interfaces.md) and its acceptance cases. `--package` writes a distribution
`cadforai-<plugin>/`; `cadforai plugin pack cadforai_plugins/belt.py` turns a workspace plugin into one.

## Sources

- `cadforai_plugins/*.py` in the workspace: the file stem is the plugin name; `test_*.py` and `conftest.py` are
  skipped; `*.cadforai.json|yaml` with an `op:` header are [composite ops](composite-ops.md).
- Distributions: entry point group `cad_for_ai.plugins` -> `Plugin(name, version, modules, data, domains)`.
- `CADFORAI_PLUGIN_PATH`, `--plugin PATH`, a pipeline's `plugins:` list.

The CLI and MCP stdio load all sources (MCP HTTP only built-ins and distributions unless `--allow-plugins`). A plugin
that fails to import is listed `broken` (E_PLUGIN) and the rest keeps working: `cadforai plugin ls`.

## An op

```python
from __future__ import annotations

import math

from cad_for_ai.plugin import CadError, Metric, PosLength, op


@op(
    "x.belt.length",
    version="0.1.0",
    cost="instant",
    stability="beta",
    domain="Analytic calculators",
    returns={"length_mm": Metric("mm", "pitch length of an open belt", priority=0)},
    examples=[
        {"params": {"d_small_mm": 20, "d_large_mm": 40, "center_mm": 100}, "expect": {"length_mm": (295.2486, 1e-3)}}
    ],
)
def length(d_small_mm: PosLength, d_large_mm: PosLength, center_mm: PosLength) -> dict:
    """Open belt pitch length from pulley diameters and center distance.

    Args:
        d_small_mm: pitch diameter of the smaller pulley.
        d_large_mm: pitch diameter of the larger pulley.
        center_mm: distance between the pulley axes.
    """
    if d_small_mm > d_large_mm:
        raise CadError("E_PARAM_RANGE", "diameters reversed", "swap the pulley diameters", param="d_small_mm")
    total = (d_large_mm + d_small_mm) / 2
    if center_mm <= total:
        raise CadError("E_PARAM_RANGE", "pulleys touch or overlap", "increase center_mm", param="center_mm")
    delta = (d_large_mm - d_small_mm) / 2
    tangent = math.sqrt(center_mm**2 - delta**2)
    arc = math.pi * total + 2 * delta * math.asin(delta / center_mm)
    return {"length_mm": 2 * tangent + arc}
```

Replies round numbers for display. `Metric(..., exact=True)` keeps 12 digits of a number that the next call needs.

The contract kit checks that:
- dimensional parameters and metrics carry unit suffixes (`_mm _deg _mm2 _g _n`) and unit types; every parameter
  has an `Args:` line; the summary is <= 90 ASCII characters; no reserved parameter names;
- there is >= 1 example and `expect` holds (one needing workspace files sets `note="manual: <why>"` and is
  not run); `stable` needs `validated_by`;
- errors are `CadError(code, msg, fix)` with registered codes (`register_error("E_X_BELT_...", exit=, fix=, doc=)`,
  `register_finding("X_BELT_...", unit=, doc=)`); bad input never raises a raw exception or returns nothing;
- file parameters open with `ctx.workspace.file_path(path)`; outputs go to `ctx.workspace.path_in(path)`;
- nothing goes to stdout; files only inside the workspace or `ctx.tmpdir()`; threads within `ctx.cpus`; two runs
  give the same rounded envelope (<= 600 tokens, summary <= 160 characters);
- module level imports only the standard library, numpy, manifold3d and `cad_for_ai.plugin`;
- produced models are valid, non-empty and have every face named; `ctx.call` targets exist.

### Name the main input

What an op makes is saved as the next version of the model in its parameter `model`, so that a second call on the same
name goes on from the first. When that parameter has another name, say so: `@op(..., produces="brep", edits="wall")`.
When the op makes something else of the model, such as a variant, a pose or a sheet, declare `derives="model"`: the
result is `<input>-<op>`, and the name of the input keeps meaning the input. Kinds of their own (a drawing or a toolpath
of a solid) need no declaration. An op that changes its input except for one value of a parameter, as the booleans do
for `op=intersect`, adds `derives_when=("op", "intersect")` to `edits`.

The name of the part is for the result of your op. A boolean that it makes on the way with `ctx.call` is saved as
`plate-boolean`, and `plate` stays what it was. Go on from the model that the call returns, not from the name.

### Resolve faces on the model you work on

`ctx.entities(ref, model)` returns ids that belong to `model`: pass the mesh when you read triangles, the exact solid
when you read faces. The caller may put the part in front of the face (`lid::lid.top`). Another part or version is
refused with both names. `ctx.selector(ref, model)` gives the text without the part, for a selector that you store.
`ctx.targets(intent, model)` gives the targets of a requirement that the model brings with it in the same form. Older
versions stored a part in front of them. One that is stored for another part keeps it, and `ctx.entities` refuses it.

An answer is stored and used again while its parameters and everything the op read through `ctx` are unchanged:
`ctx.load`, `ctx.workspace.file_path`, `ctx.settings`, `ctx.profile`, `ctx.table`, `ctx.data` and `ctx.call` record it.
Report a file you open another way with `ctx.file_dep(path)`. Work in parallel with `ctx.map`: on a thread that the op
starts itself, `ctx.workspace` and `cad_for_ai.call` do not know which call they belong to. Set `cacheable=False` for an
op that acts on the outside world or reads something that changes without a sign, such as the clock or a network
service.

An op without `produces` checks, measures or reports, so it changes no part of the user. Its calls (`ctx.call`,
`cad_for_ai.call`) go on from each other as on the command line: after `part.fillet` on the model `plate`, the next call
finds the rounded plate under that name. The copy belongs to this run of the op, and the project keeps its plate. What
the op saves under a name it has chosen, with `save_as`, or lets a recipe save, is kept. Declare `produces` for an op
that returns a model.

When a stored case, a requirement or a rule runs an op, the calls of the op write nothing into the project. A file that it
exports through one of them lies below `.cadforai/out/` then. Open it at the path in the answer
(`ctx.workspace.root / result.files["out"]`) or ask `ctx.workspace.path_in(name)` after the export: both are right in
every run. An op that goes to the file by its name in the project would find the user's file there, or none, so it is
stopped with `E_FILE_APART`. Nobody notices that in a program, a thread or a job that the op starts itself, after
`ctx.submit` before the op has read the answer, or in a library such as VTK that opens files outside of Python. On
Windows a question through a function that the op has imported by its name (`from os.path import exists`) is not noticed
either. Take the path from the answer and hand it on there.

The folder of that path stands for the folder in the project. A file that the op puts there itself, also through a
program, is found under its name by the calls and steps after it. When the op asks for another file there, it finds a copy
of the one that the project has. A list of that folder can lack files, so an op that lists it while the project has more
files there is stopped too. List the folder in the project before the export.

Do not delete an old export or move it away before you write a new one: an export replaces the file by itself. In such a
run the old one is the user's, and the op is stopped with `E_FILE_APART` before anything is gone. Files that the op has
made itself, and files of other kinds such as logs, are left to it.

Declare every file that the op writes itself as `FileOut`. The parameter holds a path below `.cadforai/out/` in such a
run, with a copy of the file that the project has under that name, so an op that adds a line to a list goes on from it.
Write to the path that you are given and name it in `files`. A place from `ctx.out_path` is the op's own in every run.

## Testing

`cad_for_ai.testing`: `call(op, **params)` (in-process), `envelope`, `approx`, `fixture_model`, `polygon(n)`,
`stub_op` (stands in for another op), `profile`, `table`. Expected values are closed forms with the formula in the
docstring; tolerances come from the declared accuracy. `pytest -p cad_for_ai.testing.pytest_plugin` isolates every
test (own workspace and per-user directories, `ws` fixture, markers, `--update-golden`).

`cadforai plugin test TARGET` (file, directory, distribution or op) runs the kit areas spec, import, schema, run,
errors, geometry, calls and accept, then the target's tests. Flags: `--areas spec,run`, `--no-tests`,
`--max-examples N`, `--timing` (import budget 0.3 s). Exit 0 when all pass; one JSON line lists the problems.

### Replay an operation's acceptance cases

The `accept` area checks a provider against the interface it implements. For a built-in
with its own acceptance cases it runs those cases in disposable workspaces, including any
bundled input files. For example, check the displacement at both ends of a pose sweep.

```sh
cadforai plugin test fe.positions --areas accept --no-tests
```

Verify `ok`, `checks.accept` and the operation name in `ops`. A missing check count
means this command did not exercise an acceptance case. For the documented examples,
run `cadforai meta.validation op=fe.positions` and inspect `evaluated`, `failed` and
`skipped`. Each acceptance case uses a relative tolerance, or an absolute tolerance
when the expected value is zero. An example uses absolute tolerances.

Expectation paths support both `rows[0].max_disp_mm` and `rows[0][1]` on this table.
The first selects a column by name. The second selects column 1 of row 0. Both indexes
start at zero. Prefer named columns when the result can change column order. The CLI
and MCP tools for reading a saved result use [dot-separated field paths](../agent-guide.md#request-one-component-or-a-table-cell).

### Examples that need earlier results

Prefer a self-contained fixture for the first example. To demonstrate a saved model,
baseline or related state, give the next `Example` an ordered tuple of `setup` calls.
Each item has the same `op` and `params` shape as an MCP `cad_call` request.

```python
from cad_for_ai.core.op import Example

example = Example(
    {"model": "sample@v1"},
    setup=(
        {
            "op": "model.tag",
            "params": {"model": "fixture:cube", "select": "cube.top", "name": "lid", "save_as": "sample"},
        },
    ),
    expect={"version": (1, 0), "tags.lid": ("cube.top", 0)},
)
```

The contract kit, reference snapshots and `meta.validation` replay prepared examples in
fresh temporary projects. A failed or incomplete setup prevents the target call. The
final example can intentionally fail a design constraint if its expected metrics explain
the result. Setup calls appear in structured descriptions and in `describe --examples`.
Review plugin code and use fixtures or inline values. A temporary workspace isolates project
state and provides no operating system sandbox for plugin code.

Use `result_from` for operations that take a stored result ID. Map each `ResultRef`
parameter to the one-based setup step that produced it. The example values remain
readable placeholders in documentation. The runner replaces them with real IDs
for this run only. Ordinary operation parameters never undergo substitution.

```python
from cad_for_ai.core.op import Example

comparison = Example(
    {"a": "r:1a2b3c4d", "b": "r:5e6f7a8b"},
    setup=(
        {"op": "measure.summary", "params": {"model": "fixture:cube"}},
        {"op": "measure.summary", "params": {"model": "fixture:box"}},
    ),
    result_from={"a": 1, "b": 2},
    expect={"n_changed": (7, 0)},
)
```

See [report.diff](../ops/report.diff.md) for the returned values and
[report.regress](../ops/report.regress.md) for a regression check that writes a case
in a temporary workspace.

## Publishing

Name distributions `cadforai-<plugin>` with the GitHub topic `cadforai-plugin`, then add an entry to
`ecosystem/plugins.json` by pull request (name, pypi, namespace, ops, implements, kit status, core version). Agents
find it with `cadforai plugin index WORDS` and in the fix of E_NOT_IMPLEMENTED; install commands are shown, never
run. A plugin op shadowing a built-in is skipped (W_PLUGIN_SHADOWED); two providers of one interface give
E_OP_CONFLICT until config `providers` picks one; another `api` than "1" gives E_PLUGIN_INCOMPATIBLE. Op versions are
semver: renaming a parameter or metric is a major version.

More: [readers and writers](readers-writers.md), [tool adapters](tool-adapters.md),
[profile kinds](profile-kinds.md), [rule packs](rule-packs.md), [fixtures](fixtures.md),
[units, intent and model kinds](units-intents-kinds.md).
