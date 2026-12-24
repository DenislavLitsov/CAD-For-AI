# Turn measurements into repeatable requirements

Use a **pipeline** to build a model and test a condition every time the parameters
change. Attach an **intent** when the requirement belongs to a model or one of its
features. Keep a **regression case** to reproduce a particular failure after a repair.

## Check a mass budget

Save the following as `block.cadforai.json` in an empty workspace. The block
has a 10 × 20 mm footprint, variable height and assumed density of 2.7 g/cm³.
Its mass budget is 17 g.

```json
{
  "cadforai": 1,
  "name": "block-mass",
  "vars": {"height_mm": 30},
  "steps": {
    "block": {
      "op": "mesh.primitive",
      "with": {"shape": "box", "size_mm": [10, 20, "=vars.height_mm"]}
    },
    "mass": {
      "op": "measure.mass",
      "with": {"model": "$block", "density_g_cm3": 2.7},
      "assert": ["mass_g <= 17g"]
    }
  },
  "outputs": {"mass_g": "$mass.data.mass_g"}
}
```

Run these commands from that workspace. The last call deliberately fails the budget.

```sh
cadforai run block.cadforai.json --dry-run
cadforai run block.cadforai.json
cadforai run block.cadforai.json --set height_mm=32
```

| Run | Evidence | Expected outcome |
| --- | --- | --- |
| Dry run | Two planned steps | Inspect dependencies before running geometry |
| 30 mm | `data.outputs.mass_g` is 16.2 | Pass by 0.8 g |
| 32 mm | `data.outputs.mass_g` is 17.28 | Fail by 0.28 g, CLI status 1 |

The reference `$block` passes the output model from one step to the next.
`$mass.data.mass_g` reads one metric from the second step. In a failed check,
`data.failed` identifies the assertion and both values. An execution error
skips dependent steps. A limit may be written in another unit, such as `0.017kg`.
See [units in formulas and limits](../domains/pipelines-and-intent.md#units-in-formulas-and-limits).
Read [design.run](../ops/design.run.md) for all parameters.
Via MCP, supply the same object as `pipeline` to `cad_run`.

## Keep a requirement with the geometry

The next example gives a pin a 10 ± 0.1 mm diameter requirement. Save the Python
code in a file and run it inside a project folder with CAD_For_AI installed.

```python
from pathlib import Path
from cad_for_ai import call, session

session(Path.cwd())
record = call(
    "model.intent",
    model="fixture:cylinder",
    kind="dimension",
    targets=["cylinder.wall"],
    params={"nominal_mm": 10, "plus_mm": 0.1, "minus_mm": 0.1},
    save_as="inspect",
)
assert record.ok, record
pin = record.models["out"]
result = call("check.intent", model=pin).unwrap()
print(result.verdict, result.data["intents"])
assert result.verdict == "pass" and result.data["passed"] == 1
```

Use the saved reference in `record.models["out"]`. The check resolves the named
targets against that revision. In Python `record.model()` retrieves an in-memory
object for direct geometry work.

The intent describes a diameter from one round wall. The two tolerance values are
positive magnitudes. Use the drawing's nominal dimension when testing conformance.
Omitting the nominal lets the operation record the current measurement when it
can resolve it. That is useful when preserving a known shape across revisions.

Check the updated model again after a geometry change. A missing toolpath, assembly
or load case can leave a requirement [incomplete](results-and-verdicts.md).
Keep the input evidence with the output.

## Choose a follow-up

- For several alternatives, [evaluate a sweep](../ops/design.sweep.md) or
  [find the smallest passing value](../recipes/design_search.md).
- To test many requirements on one part, use [check.intent](../ops/check.intent.md)
  or [report.card](../ops/report.card.md). Read missing groups explicitly.
- To retain a known failure as a test, [save a regression case](../recipes/regression_case.md)
  and run `cadforai verify` in the same project.
- For available requirement kinds, see [pipelines and intent](../domains/pipelines-and-intent.md).
