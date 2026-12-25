# design.optimize

Minimise an objective over several pipeline vars subject to constraints.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `pipeline` | `str \| dict` | required | a workspace pipeline file, object or JSON text. |
| `vars` | `dict` | required | var -> [low, high] bounds of the design vars. |
| `objective` | `str` | required | an expression over one run to minimise, e.g. "mass.mass_g" or "vars.h_mm ** 2". |
| `constraints` | `list[str]` | `[]` | expressions that must hold, e.g. "beam.max_deflection_mm <= 2". |
| `max_evals` | `int` | `50` | the most pipeline runs. |
| `integer_vars` | `list[str] \| None` | `null` | variables restricted to integers. Defaults to integer pipeline values, [] forces continuous search. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `converged` | bool | scalar | whether the search completed its stopping rule with a known feasible result |
| `feasible_count` | count | scalar | number of feasible designs evaluated |
| `unknown_count` | count | scalar | runs with missing or errored evidence |
| `search_method` | str | scalar | search method actually used |
| `best` | factor | map | the vars at the optimum, var -> value |
| `value` | factor | scalar | the objective at the optimum |
| `evaluations` | table | table | every run: <vars> objective feasible |

## Interpretation

Bounds are inclusive. Uses COBYLA with a memo of actual runs. Small integer grids are enumerated.
Only feasible evaluated points can win. Check converged and unknown_count. No global optimum is guaranteed.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PIPELINE_INVALID`, `E_EXPR_INVALID`, `E_TOO_LARGE`, `W_RUNS_ERRORED`.

## Example 1

square section mass ~ h^2; F L^3 / (3 E h^4/12) = 2 with L100, E2000, F10 -> h^4 = 1e4, h 10

Pass this object to the MCP tool `cad_call`. For `cadforai design.optimize --json -` send just `params` on stdin.

```json
{
  "op": "design.optimize",
  "params": {
    "constraints": [
      "beam.max_deflection_mm <= 2"
    ],
    "max_evals": 50,
    "objective": "vars.h_mm ** 2",
    "pipeline": "{\"cadforai\": 1, \"name\": \"cantilever\", \"vars\": {\"h_mm\": 10}, \"steps\": {\"beam\": {\"op\": \"calc.beam\", \"with\": {\"case\": \"cantilever_end\", \"length_mm\": 100, \"load_n\": 10, \"e_mpa\": 2000, \"i_mm4\": \"=vars.h_mm ** 4 / 12\", \"c_mm\": \"=vars.h_mm / 2\"}}}}",
    "vars": {
      "h_mm": [
        1.0,
        20.0
      ]
    }
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "checks": {
    "cols": [
      "id",
      "status",
      "value",
      "limit",
      "margin"
    ],
    "rows": [
      [
        "design.checks_passed",
        "pass",
        1,
        1,
        0
      ]
    ]
  },
  "data": {
    "best": {
      "h_mm": 10
    },
    "converged": true,
    "evaluations": {
      "cols": [
        "h_mm",
        "objective",
        "feasible",
        "verdict",
        "error"
      ],
      "rows": [
        [
          1,
          1,
          false,
          null,
          null
        ],
        [
          2,
          4,
          false,
          null,
          null
        ],
        [
          3,
          9,
          false,
          null,
          null
        ],
        [
          4,
          16,
          false,
          null,
          null
        ],
        [
          5,
          25,
          false,
          null,
          null
        ],
        [
          6,
          36,
          false,
          null,
          null
        ],
        [
          7,
          49,
          false,
          null,
          null
        ],
        [
          8,
          64,
          false,
          null,
          null
        ],
        [
          9,
          81,
          false,
          null,
          null
        ],
        [
          10,
          100,
          true,
          null,
          null
        ],
        [
          11,
          121,
          true,
          null,
          null
        ],
        [
          12,
          144,
          true,
          null,
          null
        ],
        [
          13,
          169,
          true,
          null,
          null
        ],
        [
          14,
          196,
          true,
          null,
          null
        ],
        [
          15,
          225,
          true,
          null,
          null
        ],
        [
          16,
          256,
          true,
          null,
          null
        ],
        [
          17,
          289,
          true,
          null,
          null
        ],
        [
          18,
          324,
          true,
          null,
          null
        ],
        [
          19,
          361,
          true,
          null,
          null
        ],
        [
          20,
          400,
          true,
          null,
          null
        ]
      ]
    },
    "feasible_count": 11,
    "search_method": "enumeration",
    "unknown_count": 0,
    "value": 100
  },
  "method": "analytic",
  "ok": true,
  "op": "design.optimize@1.0.0",
  "summary": "20 evaluations, 11 feasible, 0 unknown, best objective 100 (estimate)",
  "verdict": "pass",
  "warn": [
    {
      "code": "W_ESTIMATE",
      "msg": "steps beam: Deflection exceeds 10% of span. Verify with a large-deflection mo..."
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `best.h_mm` | 10.0 | 0.01 |

## Verification

- [`tests/ops/design/test_optimization.py::test_constrained`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_optimization.py)
- [`tests/ops/design/test_optimization.py::test_errors_and_budget`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_optimization.py)

[Related operations](../capabilities.md#design) · [Agent guide](../agent-guide.md) · `cadforai describe design.optimize --format json`
