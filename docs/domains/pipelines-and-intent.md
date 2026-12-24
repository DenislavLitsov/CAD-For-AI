---
package: WP-pipeline
tier: P0
---

# Pipelines, design intent, report card, regressions, scripts

Run many ops as one validated pipeline, state what a design must do as typed intents, check everything at once and
lock findings in as regression cases.

## Pipelines

```
design.run(pipeline=None, steps=None, vars={}, only=None, from_step=None, baseline=None, dry_run=False,
           workers=None, save_baseline=None) -> run steps failed vs_baseline outputs
cadforai run FILE [--set k=v] [--only IDS] [--from ID] [--baseline last|none|NAME|r:ID] [--dry-run] [--job]
design.sweep(pipeline, grid, metrics) -> rows(<vars> <metrics> verdict) evaluations
design.search(pipeline, var, range, goal=boundary|min|max, constraint=None, objective=None, tol=0.01,
              max_evals=20) -> best value evaluations converged
```

- `pipeline`: a `*.cadforai.json|yaml` file, or the pipeline (an object, or JSON text). Step keys: `op with assert
  needs foreach when save timeout_s retries repeat continue`.
- `"$plate"` is a step's `models.out`; `"$mass.data.mass_g"`, `"$load[1].data.safety_factor"`, `"$vars.t_mm"`,
  `"$item.f_n"`, `"$baseline.mass.data.mass_g"`; `"=vars.h_mm ** 4 / 12"` is an expression.
- Validation runs first: every problem is a `candidates` row of one `E_PIPELINE_INVALID`. Unknown vars (`--set`,
  grid keys) and metric names are errors.
- An op error skips its dependents, a failed assertion does not. `matrix: {r_mm: [1, 2]}` runs every step per
  combination (`plate@0..1`, `save: b` -> `b-0..1`); `foreach` expands one step (`load[0]`, `load[1]`).
- `baseline: last` compares with the previous run (`vs_baseline`: the 10 largest changes).
- Sweep points run in parallel; search bisects (`boundary`) or uses golden section (`min`, `max`).

## Choose several dimensions under constraints

Use [design.optimize](../ops/design.optimize.md) when a fixed set of input bounds and
inequalities describes the design. This example minimizes the area of a square section
with a deflection limit. Pass this object as the parameters of `cad_call` for `design.optimize`.

```json
{
  "pipeline": {
    "cadforai": 1,
    "name": "cantilever",
    "vars": {"h_mm": 10},
    "steps": {
      "beam": {
        "op": "calc.beam",
        "with": {
          "case": "cantilever_end", "length_mm": 100, "load_n": 10, "e_mpa": 2000,
          "i_mm4": "=vars.h_mm ** 4 / 12", "c_mm": "=vars.h_mm / 2"
        }
      }
    }
  },
  "vars": {"h_mm": [1, 20]},
  "objective": "vars.h_mm ** 2",
  "constraints": ["beam.max_deflection_mm <= 2"],
  "max_evals": 50
}
```

The integer default searches whole millimetres. All 20 sections fit the budget.
The best feasible height is 10 mm, with 100 mm² area and 2 mm predicted deflection.
Use `integer_vars=[]` for continuous dimensions or list just the discrete variables.
Bounds include both endpoints. Up to 32 variables and 3–1000 distinct evaluations
are accepted. Each evaluation runs the pipeline, so use a separate workspace for
pipelines that write files. Rerun the selected variables to save the intended model.

For an unconstrained objective with bounds, [opt.parameters](../ops/opt.parameters.md)
offers Nelder–Mead or COBYLA. Its `evaluations` is a count and `files.history` contains
the table. Both operations accept an inline pipeline, JSON text or a workspace file.
Write `steps.beam.data.max_deflection_mm` or `beam.max_deflection_mm` in expressions.

Check `search_method`, `converged`, `feasible_count` and `unknown_count`. A failed
evaluation has unknown feasibility and cannot win. A search with no feasible result
reports `incomplete` and a null best point. If every trial errors, inspect the first
error and run one point with `design.run`. Local searches can miss a better solution.
Only a completed, error-free enumeration covers an entire finite grid.

## Intents

```
model.intent(model, kind, targets, params={}, id=None, why="", near_policy=None) -> intent_id intents
model.tag(model, name, select) -> matched names
check.intent(model, kinds=None, gcode=None, run_fe=False, asm=None, pose={}) -> intents passed failed unchecked
```

Kinds (targets; params, * required) and their ops: clearance (a, b; min_gap_mm*, joint, range_deg), contact (a,
b; max_gap_mm), keep_out (region; min_gap_mm*): measure.clearance, asm.sweep with a joint; stop (a, b; joint*,
at_deg*, tol_deg): asm.sweep; min_wall (region; min_mm*): measure.thickness; z_gap_layers (a, b; min_layers),
bed_face (face): check.fdm; fit (hole, shaft; fit): fit.check; symmetry (plane, tol_mm), max_mass (max_g*,
material), envelope (max_size_mm*), dimension (a [, b]; nominal_mm, plus_mm, minus_mm), min_radius (min_mm*),
draft (min_deg, pull): measure.*; solid_zone (region; direction): gcode.coverage; no_seam: gcode.seams; load
(force_n* or pressure_mpa*, case), fixture (dofs: z is a roller), max_deflection (max_mm*): fe.voxel_static;
assert (op*, with, assert*, sev): any op.

A dimension without `nominal_mm` stores the value measured now. The verdict is `incomplete` when evidence is
missing (no `run_fe`, no `gcode`, no assembly, an op not installed: its row names it) or there are no intents.

### Distinguish a measurement from a passing requirement

Run `cadforai check.intent model=fixture:review_pair` or send the following to `cad_call`.

```json
{"op":"check.intent","params":{"model":"fixture:review_pair"}}
```

The two cubes each have 10 mm sides. The check completes with `ok=true` and `verdict=warn`.
Read `data.intents.cols` and `data.intents.rows` together. The overall count of failed
checks is zero, yet one requirement needs review.

| Intent | Status | What the agent can report |
| --- | --- | --- |
| `spacing` | `pass` | The measured gap is 0.5 mm, above the 0.3 mm minimum. |
| `bulk` | `warn` | The total volume is 2,000 mm³. It exceeds the advisory limit by 100 mm³. |
| `width` | `measured` | The outside span is 20.5 mm. There is no specified nominal or tolerance to judge. |

Use `model.intent` to capture a nominal on a new design. The second example in
[model.intent](../ops/model.intent.md) measures the outside span and converts the upper
tolerance from 0.02 cm to 0.2 mm. Review the converted value and keep the returned
`models.out` for subsequent checks.

## Report card, rules, regressions

```
report.card(model, process=fdm|sla|sls|cnc|molding|sheet|laser, asm=None, gcode=None, run_fe=False, profile=None)
  -> groups(group op verdict summary) incomplete(missing op)
check.rules(model, pack, profile=None) -> rules(id status value limit) failed
report.regress(from_result, asserts, title, file="checks.cadforai.json", source="", near_policy="fail") -> id holds
check.regress(file="checks.cadforai.json", ids=None) -> cases failed                cadforai verify
report.diff(a, b) -> changed(path a b delta delta_pct) unchanged
```

- Card groups run in parallel: validity, process, intent, walls, motion, slice, strength, regressions. Missing
  evidence names its op (`slice.run`, `fe.voxel_static`, `asm.create`, `model.intent`); an op that cannot run is
  `incomplete` and an op error `error`, never `fail`.
- Rule pack `<pack>.json` (`data/rules/`, `cadforai_profiles/rules/`): `{"rules": "<name>", "checks": [{"id", "op",
  "with", "assert", "sev", "why"}]}`.
- Regression cases `{"id", "title", "op", "with", "assert", "near_policy", "source"}` default to `near_policy:
  fail` and re-run every time.

## Scripts and composite ops

```
model.script(script=None, source=None, params={}, entry="build") -> parts tags intents rebound
```

A child process (`E_TIMEOUT`; `allow_scripts=false`: `E_SCRIPTS_DISABLED`) returns build123d or CadQuery shapes,
Manifolds, trimesh meshes or a dict of parts (saved as `<base>-<part>`; `<base>` is `save_as`, else the file
stem). Helpers in `cad_for_ai.script`: `P design tag label intent`. Calls it makes itself (`cad.call`) use the
defaults of the recipe around it, then those of the session. What the script sets with `cad.session(...)` goes before
both and replaces the session's. A repeated call runs the script again when a file it opened, asked about or listed, a
module or installed package it imported or a model it loaded has changed, or a file it wrote is gone. A script that
starts another program, opens a network connection, calls an op that is never stored (`io.write`) or changes what it
looked at (a counter in a file) runs every time. A composite op is a pipeline file in
`cadforai_plugins/` with `op: {name: x.<plugin>.<op>, version}`, `inputs` (read as `$inputs.<name>`) and
`returns: {key: {from: "$step.data.key"}}`. A pipeline's `plugins:` list is refused (`E_SCRIPTS_DISABLED`)
where plugin files are off (`allow_plugins` false, `CADFORAI_ALLOW_PLUGINS=0`).

## Accuracy

Checks keep the measuring op's accuracy band: inside it a result is `near`, which `near_policy` makes warn
or fail (regression cases: fail). Aggregates report the least exact `method` of their evidence.

## Limits

`design.search` varies one variable and assumes one transition or one minimum.
A run that errors is unknown (`W_RUNS_ERRORED`). FE load cases lie in one part.
