# opt.parameters

Minimise an objective of a pipeline over its variables.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `pipeline` | `str \| dict` | required | workspace pipeline file, object or JSON text. |
| `vars` | `dict` | required | variable -> [low, high] bounds. |
| `objective` | `str` | required | expression over the run (steps.<id>.data.<metric>, vars.<x>) to minimise. |
| `method` | `nelder_mead\|cobyla` | `"nelder_mead"` | nelder_mead or cobyla. |
| `max_evals` | `int` | `80` | maximum number of distinct runs. |
| `integer_vars` | `list[str] \| None` | `null` | variables restricted to integers. Defaults to integer pipeline values, [] forces continuous search. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `converged` | bool | scalar | whether the search completed its stopping rule with a known feasible result |
| `feasible_count` | count | scalar | number of feasible designs evaluated |
| `unknown_count` | count | scalar | runs with missing or errored evidence |
| `search_method` | str | scalar | search method actually used |
| `best` | factor | map | best value of each variable |
| `value` | factor | scalar | objective at the best point |
| `evaluations` | count | scalar | pipeline runs |

## Interpretation

Accepts a workspace pipeline or inline JSON. The compact result links to files.history for all trials.
Use design.optimize for additional constraints. A local search may miss better regions.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PIPELINE_INVALID`, `E_EXPR_INVALID`, `E_TOO_LARGE`, `W_RUNS_ERRORED`.

## Example 1

Integer x from 0 to 10. The minimum of (x - 3)^2 is zero at 3.

Pass this object to the MCP tool `cad_call`. For `cadforai opt.parameters --json -` send just `params` on stdin.

```json
{
  "op": "opt.parameters",
  "params": {
    "method": "nelder_mead",
    "objective": "steps.f.data.value",
    "pipeline": "{\"cadforai\":1,\"name\":\"bowl\",\"vars\":{\"x\":0},\"steps\":{\"f\":{\"op\":\"calc.expr\",\"with\":{\"expr\":\"(x-3)**2\",\"vars\":{\"x\":\"=vars.x\"}}}}}",
    "vars": {
      "x": [
        0,
        10
      ]
    }
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "best": {
      "x": 3
    },
    "converged": true,
    "evaluations": 11,
    "feasible_count": 11,
    "search_method": "enumeration",
    "unknown_count": 0,
    "value": 0
  },
  "files": {
    "history": ".cadforai/out/r-<id>-evaluations.json"
  },
  "method": "analytic",
  "ok": true,
  "op": "opt.parameters@1.0.0",
  "summary": "11 evaluations, 11 feasible, 0 unknown, best objective 0",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `best.x` | 3 | 0.01 |
| `value` | 0 | 0.001 |

## Verification

- [`tests/ops/design/test_optimization.py::test_parameter_methods`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_optimization.py)
- [`tests/ops/design/test_optimization.py::test_original_file_case`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_optimization.py)

[Related operations](../capabilities.md#opt) · [Agent guide](../agent-guide.md) · `cadforai describe opt.parameters --format json`
