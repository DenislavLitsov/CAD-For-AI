# Agent benchmark for CAD measurements and design checks

**12 of 12 tasks returned the expected answers in 19 CLI calls.** Those calls returned an estimated
**676 output tokens** in one local run on Windows with Python 3.14 and B-rep support, December 15, 2026.

This benchmark measures the result size of scripted requests. Each request already knows the operation
and the fields needed for the decision. It does not measure a model's ability to discover a tool, select
the right operation, plan a workflow or interpret the result.

## Reproduce the measurements

Start at the repository root with the [development environment](quickstart.md) active.
For the full set, install the B-rep dependencies. The recorded G-code inputs are included in the repository.
The benchmark does not need a slicer executable or an AI account.

```sh
python tools/bench.py
python tools/bench.py 05_sliding_fit 06_stackup
```

The first command runs all twelve workflows. The second runs two dimension-only tasks.
Standard output is one JSON object. The progress log goes to standard error. The process exits
successfully only when all requested tasks meet their criteria.

## Results by task

Each task link opens its exact inputs, requested output fields and expected values. The third column
lists the estimated response tokens for **each** external request, in order.

| Workflow | Measured answer | Output by CLI call | Total |
| --- | --- | --- | ---: |
| [Bracket mass in aluminum 6061](../bench/tasks/01_bracket_mass.json) | 50.069 g at 2.7 g/cm³ | `measure.mass` 29 | 29 |
| [Minimum clearance over 0–110° and pose replay](../bench/tasks/02_hinge_motion.json) | 0.348 mm at the minimum and on replay, 0 mm³ overlap | `print.pip_hinge` 83, `asm.create` 29, `asm.sweep` 39, `asm.interference` 31 | 182 |
| [Unfolded length of a bent sheet](../bench/tasks/03_flat_length.json) | 46.712 mm long, 467.124 mm² blank | `sheet.unfold` 32 | 32 |
| [Kerf-compensated toolpath area](../bench/tasks/04_cut_area.json) | 2,520.031 mm² for a 0.2 mm kerf | `check.laser` 27, `draw.kerf` 24 | 51 |
| [ISO 286 H7/g6 clearance at 25 mm](../bench/tasks/05_sliding_fit.json) | 0.007 to 0.041 mm signed gap | `fit.iso286` 38 | 38 |
| [Root sum of squares for three dimensions](../bench/tasks/06_stackup.json) | 59.755 to 60.245 mm | `fit.stackup` 32 | 32 |
| [Signed offset of a scan over a 10 mm cube](../bench/tasks/07_scan.json) | +0.500 mm mean and maximum | `io.read` 28, `measure.deviation` 30 | 58 |
| [Area of a transverse bore hidden from the mold pull](../bench/tasks/08_molding.json) | 62.731 mm² hidden, `fail` | `check.molding` 32 | 32 |
| [STEP round trip of a drilled bracket](../bench/tasks/09_step.json) | 1 body, 18,544.21 mm³ | `io.write` 22, `io.read` 30, `measure.summary` 29 | 81 |
| [Search for the thinnest passing wall](../bench/tasks/10_wall.json) | 0.800 mm, converged | `design.search` 30 | 30 |
| [Travel increase after removing infill](../bench/tasks/11_travel.json) | +0.148 m, 2 layers short of fill, `fail` | `gcode.compare` 38 | 38 |
| [Reject an FDM sign-off without evidence](../bench/tasks/12_card.json) | 4 checks, `incomplete` | `report.card` 73 | 73 |
| **12 tasks** | **12 accepted answers** | **19 calls** | **676** |

A failed engineering verdict can be the correct benchmark answer. The mold pull leaves a transverse
bore inaccessible. The second G-code input lacks infill on two layers. The FDM card has no toolpath
or design intents, so an unconditional pass would be wrong.

## What the numbers mean

- The runner creates a temporary workspace per task. It runs the installed `cadforai` command with
  `--json -` and `--fields`. A later request can refer to an earlier answer, for example
  `{"from": "sweep.data.at_pose"}`. The reference resolves from the actual CLI response. It can carry
  nested structures such as a pose without rounding a joint coordinate in the script.
- One invocation is one client round trip. A sweep, search or report can run many internal evaluations.
  The estimator counts each returned JSON line, including operation name, result ID, metadata and any
  displayed warnings. It excludes the trailing line break. The [estimator](../src/cad_for_ai/core/render.py)
  divides the UTF-8 byte length by 3.5 and rounds up for each response.
- Numeric expectations are `[value, absolute_tolerance]`. Boolean and text checks use exact equality.
  Thresholds include the display precision of the selected fields. For example, the hinge mesh reached
  0.348470 mm before display rounding. The circular-bore reference is 2π × 2 mm × 5 mm, or about
  62.832 mm². The polygonal fixture must agree within 0.126 mm².
- The [recorded toolpath](../tests/data/slicers/orca242_comb.gcode) and
  [controlled variant](../tests/data/slicers/orca242_comb_dropout.gcode) are copied into the travel
  task's workspace. The STEP inspection writes and reopens a real file without its sidecar.
  A separate scan task imports nine XYZ points in the model's frame and checks their signed deviation.
- The counts exclude requests, tool descriptions, file contents, reasoning, prompts and model-specific
  tokenization. They cannot predict subscription consumption. No external AI or ad hoc script comparison
  was run, so these results establish no percentage savings in cost or time.

## Check for regressions

Save a known-good report outside the source tree. With the same task files and client options, run the
next version against that report.

```sh
python tools/bench.py > previous.json
python tools/bench.py --baseline previous.json
```

The baseline must be successful and include the same ordered operations for each requested task.
Review `over_budget` if any workflow uses more than 110% of its prior output-token count.
The comparison is per task, so smaller responses on one workflow do not hide growth on another.
If the inputs or fields change, record a new baseline. The [integration tests](../tests/integration/test_agent_bench.py)
exercise the runner and the growth threshold.
