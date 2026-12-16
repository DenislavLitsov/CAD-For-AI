# Agent benchmark for CAD measurements and design checks

**12 of 12 tasks returned the expected answers in 19 CLI calls.** Those calls returned an estimated
**676 output tokens** in one local run on Windows with Python 3.14 and B-rep support, December 16, 2026.

This benchmark measures the result size of scripted requests. Each request already knows the operation
and the fields needed for the decision. It does not measure a model's ability to discover a tool, select
the right operation, plan a workflow or interpret the result. A [second set](#independent-calculations-for-a-second-set-of-tasks)
compares 38 results against a standalone script. Both sets include an [operation search check](#can-an-agent-find-the-right-operation).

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

### Measure discovery separately

Time a first catalog build, a metadata lookup and a geometry call separately.
An initial `cadforai ops --all --format json` can include scanning extensions.
Keep the same workspace, environment and plugin settings for subsequent calls.
Use a fresh process for each timed lookup and compare the same output fields.
For example, run each command five times and report the median elapsed time.

```sh
cadforai describe sheet.flange --format json --schema --examples
cadforai describe sketch.from_image --format json --schema --examples
cadforai describe measure.summary --format json --schema --examples
cadforai describe print.orient --format json --schema --examples
cadforai describe io.read --format json --schema --examples
cadforai describe check.fdm --format json --schema --examples
cadforai describe gcode.fill --format json --schema --examples
cadforai describe meta.units --format json --schema --examples
```

The last command gives a control that requires no geometry. A fresh process still
pays for Python startup, argument parsing and JSON serialization. An open MCP client
can reuse its process. Neither timing measures a model provider's response time.

The [registry tests](../tests/unit/core/test_registry.py) check that a fresh process
can describe the entire built-in catalog using an existing cache before loading the
geometry engine. They also check fixture registration, G-code diagnostic codes and
file handlers after discovery. A normal plugin or client process can already have
loaded these dependencies. The [import tests](../tests/contract/test_imports.py) time individual modules
in fresh interpreters. Run timing checks without concurrent rendering or package builds.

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
  tokenization. They cannot predict subscription consumption. The [CLI and Python comparison](../tools/bench_compare.md)
  uses the same CAD engine for these twelve cases. Both methods executed 19 operations.
  The Python wrapper returned one reply per task in 12 round trips and an estimated 392 output tokens.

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

## Independent calculations for a second set of tasks

A separate [set of twelve cases](../bench/independent/cases.json) checks whether CAD results
agree with calculations made without the CAD engine. Use this set to audit a result, decide
which method applies to a similar problem, or test whether a smaller reply still includes
the evidence you need. Run it from a development checkout with B-rep support.

```sh
python tools/bench_reference.py
python tools/bench_reference.py offset_stl supports travel --output reference-run.json
```

The [runner](../tools/bench_reference.py) makes fresh workspaces. It gives the same file
bytes or dimensions to both implementations, alternating which runs first. The
[reference program](../bench/independent/solve.py) runs in a separate Python process with
`-I -S` and uses only the standard library. The runner copies the program into its input
directory. Its JSON request contains only the case name and inputs. For the translated STL,
the program has to read the coordinates from the file. Neither process receives expected
answers. The reference code and the CAD workflows are public and written for these cases.

Both implementations must return every requested quantity. Each quantity must agree with
the expected answer and with the other implementation to the same absolute tolerance.
Boolean decisions must agree exactly. If a case fails, the process exits with a nonzero
status and suppresses aggregate cost comparisons. Inspect `tasks[].fields`, `cli_error`,
`independent_error` and `comparison_error` for evidence. A failed engineering check can
still be a correct measurement, as in the offset fit.

### Results and assumptions

**All 38 comparisons passed** on Windows with Python 3.14 on December 16, 2026.
The last two columns estimate the output tokens returned to the caller, including
intermediate references for the CLI. The reference emits only the requested answers.

| Case | Independent calculation and observed CAD result | CLI | Script |
| --- | --- | ---: | ---: |
| `offset_stl` | Signed tetrahedral volumes and first moments of a binary STL. 180 mm³, 0.414 g, centre at (6, 0.25, 7.5) mm. | 57 | 24 |
| `ring` | Difference of two regular 48-sided polygons times height. 4,510.99 mm³ and 5.052 g. | 29 | 17 |
| `perforated_plate` | Subtract the through-hole volume and first moments. 5,988.67 mm³, centre at (−0.546, 0.252) mm in the plate plane. | 80 | 25 |
| `slide` | Two axis-aligned cubes approach monotonically. Minimum gap 1.75 mm at 6.75 mm displacement, zero overlap. | 60 | 14 |
| `stack` | Signed nominal lengths with independent symmetric variation in quadrature. 29.6 mm nominal, 29.256 to 29.944 mm. | 33 | 22 |
| `offset_fit` | Diametral gap 0.018 mm. With variation and parallel offset the radial bounds are 0.003 to 0.015 mm. The 0.004 mm minimum fails by 0.001 mm. | 53 | 47 |
| `bend` | Neutral-axis arc 2.985 mm. Two outer setbacks less the arc give 1.346 mm deduction. | 33 | 20 |
| `supports` | Force and moment equilibrium under a uniform pressure and a point load. The voxel solution gives 16.4 N left and 11.6 N right. | 67 | 9 |
| `spring` | Linear close-coiled spring with two inactive end turns. 4.1016 N/mm, 16.41 N and 10.5 mm to solid height. | 40 | 19 |
| `gears` | External spur pair with a 20° pressure angle. 45 mm spacing, −0.6667 coupling, 21.84 N radial and 63.85 N normal. | 46 | 34 |
| `blank` | 210 mm perimeter, one pierce. 21.3 s at 10 mm/s plus 0.3 s piercing, excluding repositioning. | 33 | 13 |
| `travel` | Parse [absolute linear moves](../bench/independent/travel.gcode). Two deposited layers, two retractions and 18 mm of travel including 1 mm vertically. | 70 | 13 |
| **12 cases** | **38 matching values and decisions** | **601** | **257** |

For `supports` the CLI requests two [named force components](agent-guide.md#request-one-component-or-a-table-cell),
convergence and the count of shared constrained components. The same check using the
full reaction table returned 151 estimated tokens. With the two paths it returned 67.
The solver still computes and stores the complete table. Read it when auditing a new
support layout or identifying which support carries which load.

### What the scripts measure

| Measurement | CLI | Standalone script |
| --- | ---: | ---: |
| Accepted cases | 12 | 12 |
| External requests | 17 | 12 |
| Retries | 0 | 0 |
| Bytes in JSON requests | 1,758 | 1,211 |
| Bytes in operation names and comma-separated field selectors outside JSON | 889 | 0 |
| Bytes in JSON replies | 2,076 | 879 |

The script already contains 6,492 bytes of task-specific Python with LF line endings.
It is convenient for repeated calculations under these exact assumptions. It has no
general STEP reader, CAD construction history, joint solver, mesher or manufacturing
profile library. For example, the reference checks the vertical forces by equilibrium.
It cannot recover stresses or displacements. Use CAD_For_AI when an agent must work on
actual geometry, retain a model, change parameters, verify a revision or inspect a wider
set of cases. The synthetic G-code fixture is for measurement only.

The counts omit executable names, shell flags, fixture bytes, prompts and the work of
writing either workflow. No retries are attempted. `elapsed_ms` includes process startup
and local computation. Hardware, load, caches and interpreter versions affect it.
Run repeated trials on the same idle machine before drawing timing conclusions. The
runner also records fingerprints for cases, normalized text sources, supplied inputs,
the catalog and the report. Use a fresh `--output` filename. Existing reports are
preserved. See the [integration tests](../tests/integration/test_agent_reference.py)
for the digest check, deliberate input failures and tolerance boundaries.

## Can an agent find the right operation?

Both [comparison tools](../tools/bench_compare.md) run a separate search using the
request text alone. The comparison counts a hit if the designated operation occurs
in the first three results. The control orders operations by the number of shared
words. Both use the same local catalog. For the independent set the target is the
final CLI operation. For the original set it is the designated decision step.

| Public query set | Registry hits | Word overlap hits | Distinct workflow steps retrieved by the registry |
| --- | ---: | ---: | ---: |
| Original task titles | 12 of 12 | 9 of 12 | 15 of 19 |
| Independent calculation requests | 12 of 12 | 10 of 12 | 15 of 17 |

The second set initially found 9 of 12 target operations. Adding vocabulary for
centroids, solid volume and slider motion improved these public regressions. The
top three still omit `part.primitive` for the drilled plate and `asm.create` for the
slider. Use a second search for setup steps and inspect their examples. The queries
are known to the developers. A blind study of how people or independent AI clients
choose tools would require new prompts and recorded decisions.
