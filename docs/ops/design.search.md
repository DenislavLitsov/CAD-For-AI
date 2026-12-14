# design.search

Search a pipeline var: constraint boundary, minimum or maximum.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `pipeline` | `str \| dict` | required | a workspace file, or the pipeline. |
| `var` | `str` | required | a var of the pipeline. |
| `range` | `tuple[float, float]` | required | [low, high]. |
| `goal` | `min\|max\|boundary` | `"boundary"` | bisection, or golden section. |
| `constraint` | `str \| None` | `null` | e.g. "c.volume_mm3 >= 8000". |
| `objective` | `str \| None` | `null` | to minimise / maximise. |
| `tol` | `float` | `0.01` | stop width. |
| `max_evals` | `int` | `20` | most runs. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `best` | factor | scalar | the var value found (in the var's own unit) |
| `value` | factor | scalar | objective at best (boundary: the constraint's left side) |
| `evaluations` | table | table | every run: <var> objective constraint_ok (null: errored) [error] |
| `converged` | bool | scalar | the bracket is narrower than tol |

## Interpretation

A run that errors is unknown, never infeasible.

[Diagnostics](../errors.md) include `E_PIPELINE_INVALID`, `E_EXPR_INVALID`, `W_RUNS_ERRORED`.

## Example 1

the smallest edge s of a box with V = s^3 >= 8000 mm3: s = 20.00

Pass this object to the MCP tool `cad_call`. For `cadforai design.search --json -` send just `params` on stdin.

```json
{
  "op": "design.search",
  "params": {
    "constraint": "c.volume_mm3 >= 8000",
    "pipeline": "{\"cadforai\":1,\"name\":\"c\",\"vars\":{\"s\":10.0},\"steps\":{\"c\":{\"op\":\"mesh.primitive\",\"with\":{\"shape\":\"box\",\"size_mm\":\"=[vars.s]*3\"}}}}",
    "range": [
      10.0,
      30.0
    ],
    "var": "s"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "best": 0.01
  },
  "data": {
    "best": 20,
    "converged": true,
    "evaluations": {
      "cols": [
        "s",
        "objective",
        "constraint_ok"
      ],
      "rows": [
        [
          10,
          1000,
          false
        ],
        [
          30,
          27000,
          true
        ],
        [
          20,
          8000,
          true
        ],
        [
          15,
          3375,
          false
        ],
        [
          17.5,
          5359,
          false
        ],
        [
          18.75,
          6592,
          false
        ],
        [
          19.38,
          7273,
          false
        ],
        [
          19.69,
          7631,
          false
        ],
        [
          19.84,
          7814,
          false
        ],
        [
          19.92,
          7907,
          false
        ],
        [
          19.96,
          7953,
          false
        ],
        [
          19.98,
          7977,
          false
        ],
        [
          19.99,
          7988,
          false
        ]
      ]
    },
    "value": 8000
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "design.search@1.0.0",
  "summary": "s = 20 (smallest value that holds); 13 runs"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `best` | 20.0 | 0.01 |

## Verification

- [`tests/ops/design/test_search.py::test_int_var`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_search.py)
- [`tests/ops/design/test_search.py::test_errored_runs`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_search.py)
- [`tests/ops/design/test_search.py::test_unknown_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_search.py)
- [`tests/ops/design/test_search.py::test_int_golden`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_search.py)
- [`tests/ops/design/test_search.py::test_smallest_clearance_meeting_min_gap`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_search.py)
- [`tests/ops/design/test_search.py::test_golden_section_minimum`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_search.py)
- [`tests/ops/design/test_search.py::test_boundary_without_transition`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_search.py)
- [`tests/ops/design/test_search.py::test_every_evaluation_cached`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_search.py)

[Related operations](../capabilities.md#design) · [Agent guide](../agent-guide.md) · `cadforai describe design.search --format json`
