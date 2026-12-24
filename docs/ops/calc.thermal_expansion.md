# calc.thermal_expansion

Compute free linear expansion or contraction using a constant coefficient.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `length_mm` | `float mm >0` | required | reference length. |
| `delta_c` | `float c` | required | final minus initial temperature. |
| `alpha_per_c` | `float per_c \| None` | `null` | linear expansion coefficient per degree Celsius. |
| `material` | `ProfileRef \| None` | `null` | profile instead of alpha_per_c. |

Choose at most one of `alpha_per_c`, `material`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `delta_mm` | mm | scalar | signed change of length |
| `strain_ratio` | ratio | scalar | free thermal strain |

[Diagnostics](../errors.md) include `E_PROFILE_INVALID`, `E_PARAM_MISSING`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai calc.thermal_expansion --json -` send just `params` on stdin.

```json
{
  "op": "calc.thermal_expansion",
  "params": {
    "alpha_per_c": 2.31e-05,
    "delta_c": 50,
    "length_mm": 100
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-10
  },
  "data": {
    "delta_mm": 0.1155,
    "strain_ratio": 0.001155
  },
  "method": "analytic",
  "ok": true,
  "op": "calc.thermal_expansion@1.0.0",
  "summary": "delta_mm 0.1155, strain_ratio 0.001155"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `delta_mm` | 0.1155 | 1e-08 |
| `strain_ratio` | 0.001155 | 1e-08 |

## Verification

- [`tests/ops/calc/test_formulas.py::test_thermal`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_formulas.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.thermal_expansion --format json`
