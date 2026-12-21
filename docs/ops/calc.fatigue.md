# calc.fatigue

Estimate a fatigue safety factor from alternating and mean stresses.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `sigma_a_mpa` | `float mpa` | required | alternating stress amplitude. |
| `sigma_m_mpa` | `float mpa` | required | mean stress. |
| `se_mpa` | `float mpa` | required | endurance limit. |
| `uts_mpa` | `float mpa` | required | ultimate tensile strength. |
| `yield_mpa` | `float mpa \| None` | `null` | yield strength, required for Soderberg. |
| `criterion` | `goodman\|gerber\|soderberg` | `"goodman"` | mean-stress correction. |
| `required_factor` | `float` | `1.0` | minimum acceptable fatigue and peak yield factors. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `peak_stress_mpa` | mpa | scalar | largest absolute stress over the cycle |
| `yield_factor` | factor | scalar | peak yield margin if yield strength is supplied |
| `mean_used_mpa` | mpa | scalar | tensile part of mean stress used for fatigue |
| `criterion` | enum | scalar | mean stress correction applied |
| `safety_factor` | factor | scalar | fatigue safety factor under proportional loading |

## Interpretation

Proportional loading with no fatigue credit for compression. Supply an adjusted endurance limit.
The static peak check runs separately if yield strength is supplied. No life in cycles is inferred.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_MISSING`.

## Example 1

Goodman with proportional loading gives 1/n = 100/200 + 100/400 = 3/4

Pass this object to the MCP tool `cad_call`. For `cadforai calc.fatigue --json -` send just `params` on stdin.

```json
{
  "op": "calc.fatigue",
  "params": {
    "se_mpa": 200,
    "sigma_a_mpa": 100,
    "sigma_m_mpa": 100,
    "uts_mpa": 400
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-10
  },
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
        "calc.fatigue_factor",
        "pass",
        1.33333,
        1,
        0.333333
      ]
    ]
  },
  "data": {
    "criterion": "goodman",
    "mean_used_mpa": 100,
    "peak_stress_mpa": 200,
    "safety_factor": 1.333,
    "yield_factor": null
  },
  "method": "analytic",
  "ok": true,
  "op": "calc.fatigue@1.0.0",
  "summary": "PASS calc.fatigue_factor 1.33333 factor",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `safety_factor` | 1.3333333333333333 | 1.3333333333333332e-06 |

## Verification

- [`tests/ops/calc/test_service.py::test_fatigue`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_service.py)
- [`tests/ops/calc/test_service.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_service.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.fatigue --format json`
