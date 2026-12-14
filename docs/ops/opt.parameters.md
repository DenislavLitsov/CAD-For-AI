# opt.parameters

Minimise an objective of a pipeline over its variables.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `pipeline` | `str` | required | the pipeline file whose vars are optimised. |
| `vars` | `dict` | required | variable -> [low, high] bounds. |
| `objective` | `str` | required | expression over the run (steps.<id>.data.<metric>, vars.<x>) to minimise. |
| `method` | `nelder_mead\|cobyla` | `"nelder_mead"` | nelder_mead or cobyla. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `best` | factor | map | best value of each variable |
| `value` | factor | scalar | objective at the best point |
| `evaluations` | count | scalar | pipeline runs |

## Interpretation

Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

minimise (x - 3)^2 over [0, 10]: the analytic minimum is x = 3 (+- 0.01)

```json
{
  "expect": {
    "best.x": [
      3.0,
      0.0033333333333333335
    ]
  },
  "params": {
    "method": "nelder_mead",
    "objective": "steps.f.data.value",
    "pipeline": "opt_quadratic.cadforai.json",
    "vars": {
      "x": [
        0,
        10
      ]
    }
  }
}
```

[Related operations](../capabilities.md#opt) · [Agent guide](../agent-guide.md) · `cadforai describe opt.parameters --format json`
