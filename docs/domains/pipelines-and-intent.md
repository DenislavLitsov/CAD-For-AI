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
stem). Helpers in `cad_for_ai.script`: `P design tag label intent`. A composite op is a pipeline file in
`cadforai_plugins/` with `op: {name: x.<plugin>.<op>, version}`, `inputs` (read as `$inputs.<name>`) and
`returns: {key: {from: "$step.data.key"}}`. A pipeline's `plugins:` list is refused (`E_SCRIPTS_DISABLED`)
where plugin files are off (`allow_plugins` false, `CADFORAI_ALLOW_PLUGINS=0`).

## Accuracy

Checks keep the measuring op's accuracy band: inside it a result is `near`, which `near_policy` makes warn
or fail (regression cases: fail). Aggregates report the least exact `method` of their evidence.

## Limits

No `design.optimize` yet. A search varies one var and assumes one transition or one minimum; a run that errors is
unknown (`W_RUNS_ERRORED`). FE load cases lie in one part.
