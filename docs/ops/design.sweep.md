# design.sweep

Run a pipeline at every grid point of its vars in parallel and tabulate metrics.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `pipeline` | `str \| dict` | required | a workspace file, or the pipeline (object or JSON text). |
| `grid` | `dict[str, list]` | required | var -> values; every combination runs. |
| `metrics` | `list[str]` | required | expressions per run, e.g. "mass.mass_g". |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `rows` | table | table | one row per grid point: <vars> <metrics> verdict (null when the pipeline checks nothing) |
| `evaluations` | count | scalar | pipeline runs |

## Interpretation

Points run in parallel on the pool's workers. Unknown vars or metric names are errors. W_RUNS_ERRORED names
metrics a run cannot read (null: its step errored) and assertions that cannot be judged (the run fails).

[Diagnostics](../errors.md) include `E_PIPELINE_INVALID`, `E_EXPR_INVALID`, `E_PARAM_RANGE`, `W_RUNS_ERRORED`.

## Example 1

a box of edge s: V = s^3 = 1000 and 8000 mm3

Pass this object to the MCP tool `cad_call`. For `cadforai design.sweep --json -` send just `params` on stdin.

```json
{
  "op": "design.sweep",
  "params": {
    "grid": {
      "s": [
        10,
        20
      ]
    },
    "metrics": [
      "c.volume_mm3"
    ],
    "pipeline": "{\"cadforai\":1,\"name\":\"c\",\"vars\":{\"s\":10.0},\"steps\":{\"c\":{\"op\":\"mesh.primitive\",\"with\":{\"shape\":\"box\",\"size_mm\":\"=[vars.s]*3\"}}}}"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "evaluations": 2,
    "rows": {
      "cols": [
        "s",
        "c.volume_mm3",
        "verdict"
      ],
      "rows": [
        [
          10,
          1000,
          null
        ],
        [
          20,
          8000,
          null
        ]
      ]
    }
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "design.sweep@1.0.0",
  "summary": "2 runs of c: 2 without failures, 0 failing"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `evaluations` | 2 | 0.0 |

## Verification

- [`tests/ops/design/test_sweep.py::test_3x3_grid_returns_9_rows`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_sweep.py)
- [`tests/ops/design/test_sweep.py::test_grid_points_run_in_parallel`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_sweep.py)
- [`tests/ops/design/test_sweep.py::test_metrics_read_step_data`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_sweep.py)
- [`tests/ops/design/test_sweep.py::test_unknown_names_are_rejected`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_sweep.py)

[Related operations](../capabilities.md#design) · [Agent guide](../agent-guide.md) · `cadforai describe design.sweep --format json`
