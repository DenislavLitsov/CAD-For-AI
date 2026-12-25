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
  `"$item.f_n"`, `"$baseline.mass.data.mass_g"`; `"=vars.h_mm ** 4 / 12"` is an expression
  ([units](#units-in-formulas-and-limits)).
- Refer to a result by its step (`$body`). In the workspace a step is called as any call is: a step that changes a
  model saves the next version of it (`plate@v2`), one that makes a new model is called after the step. `save: body`
  gives it a name of its own. The table `steps` shows under `model` what each step has saved. `body` without the `$` is a
  model of the workspace. When that is one from before the run, although a step has this id, `W_VERSION_RACE` says so.
- Steps that change the same step make variants: `left` and `right`, both with `a: $plate`, are two plates with one cut
  each. `plate` alone means the one that was saved last, which can be either. `W_VERSION_RACE` says which one it is and
  which are missing in it. For one part with both cuts let the second step start from the first (`a: $left`). For
  variants give each its own name with `save:`. Nothing is said when every variant can be found under another name: two
  copies of `$pin` that are moved and cut from the plate are where they belong. A drawing, a zone for the slicer or an
  overlap that is made of a variant does not hold it.
- Validation runs first: every problem is a `candidates` row of one `E_PIPELINE_INVALID`. Unknown vars (`--set`,
  grid keys) and metric names are errors.
- An op error skips its dependents, a failed assertion does not. `matrix: {r_mm: [1, 2]}` runs every step per
  combination (`plate@0..1`, `save: b` -> `b-0..1`); `foreach` expands one step (`load[0]`, `load[1]`).
- The verdict covers the assertions and the steps with a verdict of their own. `design.checks_passed` counts how many
  were evaluated and how many hold. A run that only builds or measures has no verdict, and its summary says "nothing
  checked". In a sweep the `verdict` column is null then. For the best design of an optimizer its constraints count too.
- `baseline: last` compares with the previous run (`vs_baseline`: the 10 largest changes).
- Sweep points run in parallel; search bisects (`boundary`) or uses golden section (`min`, `max`).

### Units in formulas and limits

Assertions, `when`, `=` values, `constraint`, `objective`, `metrics`, rule packs, `assert` intents, regression cases
and [calc.expr](../ops/calc.expr.md) share one formula language. A name has the unit it ends in. End every name in its
unit and leave all conversions out: then none of the special cases below can come up.

| You write | It means |
| --- | --- |
| `l10_h >= 2000h`, `time_h <= 90min` | The limit is converted into the unit of the name. A failed limit shows both sides in that unit. |
| `l10_h >= 2000` | A number without a unit counts in the unit of the name beside it. |
| `1in + vars.gap` | Beside a written unit it counts in the standard unit of that kind: mm, mm2, mm3, g, s, N, N mm, MPa, deg. |
| `area_mm2 >= pi * 5mm**2` | 25π mm². The power belongs to the value. `5mm2` is 5 mm², and `10N/mm**2` is 10 MPa. |
| `torque_nmm >= 5000N*mm` | `N*mm` and `N*m` are torques. Beside a name in joules they are energies. |
| `sin(30deg)`, `sin(turn_deg)` | The sine of that angle. A number without a unit is in radians. In `exp(mu * wrap_deg)` the angle counts in radians, too. |
| `max_temp_degc - 20C <= 45K` | A rise of 45 K. Beside a difference of two temperatures every value in K is a difference, also `vars.limit_k`. `max_temp_degc <= 350K` compares with a temperature, 76.85 °C. |
| `max_temp_degc <= 350K - 20K` | 56.85 °C. In a sum, a value in K from 200 on is a temperature and a smaller one a difference. |
| `l10_h / 1000h >= 1.5` | A share of a limit, or a safety factor. A quotient of one kind is a pure number, whatever its units are. `100 * mass_g / 0.5kg <= 85pct` compares two percentages. |
| `"time_h": "=90min"` | 1.5. A formula gives a parameter or an output in the unit of its name. |
| `"vars": {"wall_mm": "2", "gap_mm": "0.5 cm"}` | Numbers in quotes are numbers. |
| `load_n <= vars.limit_kn` | A variable may end in any spelling of a unit, such as `length_cm`, `e_gpa`, `stress_n_mm2`, `vc_m_min`, `time_hours` or `gap_microns`. Words may follow it: `load_kn_max`, `load_kn_per_bolt`. A unit that [meta.units](../ops/meta.units.md) does not know is none: `speed_mph` is a plain number. |
| `vars.slope_mm_per_m * vars.span_m` | A length in mm. A rate has the unit that its name states, such as `cte_um_per_m_k`, `dose_ml_per_l`, `loss_pct_per_h`, `tolerance_ppm` or `inch_to_mm`. |
| `vars.spindle_rpm * vars.pitch_mm` | A feed in mm/min. Beside a speed, turns are counted. |
| `100 * 19 * vars.box_l` | `box_l` is a plain number. See [names that end in a letter](#names-that-end-in-a-letter). |

Different kinds are refused with `E_EXPR_INVALID`, such as `mass_g <= 5mm` or `torque_nmm <= 5N`. So are arithmetic
and `<`, `<=`, `>`, `>=` on other text. `==`, `!=` and `in` compare text as before.

A limit gives one verdict. A comma makes two values of it, so `20,000h` and `0,35mm` are refused: write `20000h` and
`0.35mm`. An assertion that gives a list or only calculates a number, such as `l10_h - 5000` or `abs(size_mm[0] - 50)`,
fails.

You can convert names by hand. `time_s / 3600 <= 5h`, `time_s / 60 / 60 <= 5h` and `sin(turn_deg * pi / 180)` are
right, because these numbers are the step between the two units. Several steps may follow each other, and a percentage
may stand between them with its 100: `vars.load_lbf * 4.448 / 1000 <= 2kN`,
`volume_mm3 * vars.infill_pct / 100 / 1000 <= 50ml`. In a sum, convert every part:
`vars.hours * 3600 + vars.minutes * 60`. Steps such as 4.448 or 0.01745 may be rounded, but 99 is not 100.

Any other number is a factor. A constant of a handbook is read with its geometry: `31.42 * vars.d_cm` is a
circumference in mm (10 π), and `3.142 * vars.d_cm` one in cm. Whole numbers in variables, `len(...)` and calculated
numbers count pieces, so `span_mm / vars.holes >= 1cm` compares the distance of the holes, also of ten. Give a variable
that converts a name that says so, such as `mm_per_inch`.

A formula with two readings is refused, and the error says how to write each of them:

- A step to a third unit: `time_s / 60 <= 5h`. A step in one part of a sum only: `vars.a_kn * 1000 + vars.b_kn <= 1500N`.
- A step with another number in it. `vars.load_kn * 250 <= 500N` can be a quarter of the load in N or 250 loads.
- Ten between mm and cm beside a written limit. `span_mm / 10 >= 1cm` can be the distance of ten holes or the span in cm.
- A hundred that can belong to a percentage: `area_mm2 * vars.fill / 100 <= 5cm2`. End the name of a percentage in `_pct`.
- One beside a percentage. The 1 in `1 + vars.shrink_pct` can be the whole or one percent. Write
  `1 + vars.shrink_pct / 100` or `100 + vars.shrink_pct`.
- A rate. `bow_mm <= 3 * vars.span_m`, `bow_mm / vars.span_m <= 3` and `"drop_mm": "=vars.slope * vars.span_m"` can
  mean so many mm on each metre or a plain number. Write `3mm/1m`, or call the variable `slope_mm_per_m`.
- A number without a unit, converted by hand beside a written limit: `a * b * c / 1000 <= 500ml`. Leave the `/ 1000` out.
- A temperature or a difference: `max_temp_degc - 20 <= 300K`. Write `20C` for a temperature and `20K` for a difference.

Names alone may hide a unit in a factor: `mass_g + 100*max_deflection_mm` is a weighted objective and
`length_mm / 60 <= time_s` a feed of 60 mm/s. Without a factor, `mass_g + max_deflection_mm` is refused. A variable
without a unit in its name fits any kind, so `volume_mm3 <= 20mm * 30mm * vars.h` works. Beside a written unit the others
must fit together: `density_g_cm3 * 20mm * 30mm * vars.h <= 50g` is refused, because g/cm³ times mm³ is not in grams.

### Names that end in a letter

The names of results always end in their unit. Variables, outputs, `foreach` names and joints have names that you choose,
and `box_h` is a height, not a time in hours. These rules hold for them, also when they come back in `outputs`, `best` or
`pose`:

| Name | It is |
| --- | --- |
| `load_n`, `mass_g`, `time_h`, `thickness_m`, `volume_l`, `temp_k` | in that unit, because another word says so |
| `box_l`, `box_h`, `hole_d`, `hole_n`, `slot_m3` | a plain number in every product, as in `100 * 19 * vars.box_l` |
| `box_h <= 90min`, `volume_mm3 <= box_l` | refused: alone beside a time or a volume it can be a unit after all |
| `limit_h`, `max_l`, `tank_l`, `print_h`, `pipe_m` | in hours, litres or metres beside a time, a volume or a length, refused in a product |
| `time_min`, `length_in` | minutes or the shortest time, inches or an inner length: refused beside another unit. `max_time_min` is in minutes |
| `limit_k`, `margin_k`, `bed_c` | a temperature or a difference, like `45K` and `45C`: what stands beside it decides |
| `load_lb`, `torque_ft_lb`, `gap_mm_min` | pounds of mass or of force, a minimum or a speed: whichever fits the other side |
| `d_m`, `wall_m`, `r_in`, `wall_min` | a mean, inner and a minimum: a plain number, unless `d_m` stands beside a limit in metres |
| `foot`, `feet`, `flow_meter`, `hole_cc` | parts and distances of a design. They are units behind a word for a length or a volume: `length_feet`, `volume_cc` |

A name such as `box_height_mm` or `limit_time_h` is always clear. So is a value with its unit: `"tank_l": "2 l"`.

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
at_deg*, tol_deg): asm.sweep; min_wall (region; min_mm*): measure.thickness; z_gap_layers (a, b; min_layers,
printer), bed_face (face): check.fdm; fit (hole, shaft; fit): fit.check; symmetry (plane, tol_mm), max_mass (max_g*,
material), envelope (max_size_mm*), dimension (a [, b]; nominal_mm, plus_mm, minus_mm), min_radius (min_mm*),
draft (min_deg, pull): measure.*; solid_zone (region; direction): gcode.coverage; no_seam: gcode.seams; load
(force_n* or pressure_mpa*, case), fixture (dofs: z is a roller), max_deflection (max_mm*): fe.voxel_static;
assert (op*, with, assert*, sev): any op. Its `with` leaves the model out, for example `{"entity": "bore.wall"}` for
measure.radius: the model that is checked is meant, and the selector stays on its face. A filter such as
`faces(type=cyl)` takes in faces that are added later where the check looks at all of them; `W_INTENT_PARTIAL` says
where it does not ([more](../concepts/model-references.md#what-a-tag-means-after-the-next-step)).

A dimension without `nominal_mm` stores the value measured now. An `assert` on a metric that its op does not return is
refused. The verdict is `incomplete` when evidence is missing (no `run_fe`, no `gcode`, no assembly, an op not
installed: its row names it) or there are no intents. A row with status `error` could not be judged: it holds an error
code instead of a value, and the summary gives the reason. The check leaves the model and its versions as they are.
A requirement between two parts belongs to an assembly: `asm.create`, then targets such as `lid/lid.bottom`.

### Check where a joint stops

A `stop` holds when the two parts block each other at `at_deg` and not before. `check.intent` needs the assembly
(`asm=`). It turns the joint from its home position, for a printed joint the pose on the bed, to a little beyond
`at_deg`, whatever range the joint has. The first angle at which the parts overlap is the stop. Touching is not enough,
because a closed lid rests on its base.

| The row says | Meaning |
| --- | --- |
| `pass`, value 30, limit 30 | The parts block each other within `tol_deg` (0.5) of `at_deg`. |
| `fail`, value 6.08, "before the stop at 30 deg" | Something is in the way. |
| `fail`, value 0, "overlap by 110 mm3 at home" | The parts are stuck where they are printed, for example because a cut was forgotten. |
| `fail`, no value, "no stop up to 31 deg" | The parts pass each other. The text goes on with what the requirement says about it, for a printed hinge how high part a has to be and on which side. |

A joint with stops on both sides has one requirement for each. When `at_deg` is the home position itself, the end of the
joint's range at that position tells which side is meant.

A lid that turns on the edge of its base touches it in every pose, so no gap shows that something stands between two of
them. The motion is then looked at every 1 mm of travel, less often for parts of some metres. What gets in the way is
found when it and the moving part are thicker than that together. Two sheets of 0.4 mm can still pass each other unseen.

The summary has room for one reason, that of the worst requirement. `reasons` holds all of them, by requirement: what is
wrong where the numbers of its row do not say it, or what is missing to judge it.

`z_gap_layers` counts the empty layers of its `printer`, the one the joint was made for. Without one it takes the
default printer of the project. When the profile is not there any more, the requirement stays unchecked.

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
report.regress(from_result, asserts, title, file="checks.cadforai.json", source="", near_policy="fail", pinned=False)
  -> id holds guards
check.regress(file="checks.cadforai.json", ids=None) -> cases failed                cadforai verify
report.diff(a, b) -> changed(path a b delta delta_pct) unchanged
```

- Card groups run in parallel: validity, process, intent, walls, motion, slice, strength, regressions. Missing
  evidence names its op (`slice.run`, `fe.voxel_static`, `asm.create`, `model.intent`); an op that cannot run is
  `incomplete` and an op error `error`, never `fail`.
- Rule pack `<pack>.json` (`data/rules/`, `cadforai_profiles/rules/`): `{"rules": "<name>", "checks": [{"id", "op",
  "with", "assert", "sev", "why"}]}`.
- Regression cases `{"id", "title", "op", "with", "assert", "near_policy", "source", "pinned"}` default to `near_policy:
  fail` and re-run every time. They change no model and no file: a case that rounds an edge rounds a copy, and one that
  exports a part writes to `.cadforai/out/`. The steps after it find the file under the name from the case, and `path` and
  `files` in an assertion hold that name. A script or an op of a plugin takes the path from the answer of the export.
- `report.regress` runs the case once before it adds it. `holds` says how that went. A case that cannot run is refused with
  the reason, and so is a metric that the op does not return.
- A case checks the newest version of a part, also when `part@v1` was measured; `guards` names what it checks. `pinned=true`
  keeps the version. A call that compares two versions of one part keeps the older one, and a recipe or a script keeps
  every version that it names. When a case checks an old version without `pinned: true`, `W_CASE_PINNED` says so.
- A case that could not be judged (the model is gone, a parameter or metric does not exist, the time is up) is `error`
  with the reason in the column `why`. It counts as failed, and `verdict != 'fail'` or `len(findings) == 0` do not help
  it to pass. A case that expects an error says so with `ok` or `error.code`. The cases that need attention come first in
  the table. When a case fails because of the verdict of its op, `why` holds what the op says.
- For a recipe `why` names the step that could not run: what the other steps have measured is still judged, and a case
  that expects the failure reads `verdict` or `failed`. The same goes for an op made of steps, for a recipe that is a
  step of another one (`inner` in `failed`) and for a sweep in which no run was complete. Requirements and rule packs
  judge such answers in the same way.
- Cases go into `checks.cadforai.yaml` when only that exists; its comments stay. With a JSON file beside it both are run
  (`W_CASE_FILES`). `report.card` and `check.regress` run all cases and cannot be cases themselves.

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
looked at (a counter in a file) runs every time.

A script that opens an export by itself takes the path from the answer, `cad.call("io.write", ...).files["out"]`, or gets
it from the step before as a parameter, `params: {file: $export.files.out}`. Inside a check the file does not lie under
its name in the project, and a script that looks for it there stops with `E_FILE_APART`. So does one that deletes or
moves away an old export first: leave that out, because an export replaces the file by itself. Beside the export the
script finds the other files of the project's folder one by one, but it cannot list them there. A file that the script
writes without the toolkit goes where the script says, inside a check as well.

A composite op is a pipeline file in
`cadforai_plugins/` with `op: {name: x.<plugin>.<op>, version}`, `inputs` (read as `$inputs.<name>`) and
`returns: {key: {from: "$step.data.key"}}`. A pipeline's `plugins:` list is refused (`E_SCRIPTS_DISABLED`)
where plugin files are off (`allow_plugins` false, `CADFORAI_ALLOW_PLUGINS=0`).

## Accuracy

Checks keep the measuring op's accuracy band: inside it a result is `near`, which `near_policy` makes warn
or fail (regression cases: fail). Aggregates report the least exact `method` of their evidence.

## Limits

`design.search` varies one variable and assumes one transition or one minimum.
A run that errors is unknown (`W_RUNS_ERRORED`). FE load cases lie in one part.
