# calc.bend_allowance

Calculate bend allowance and outside deduction for one sheet-metal bend.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `thickness_mm` | `float mm >0` | required | sheet thickness. |
| `radius_mm` | `float mm >0` | required | inside bend radius. |
| `angle_deg` | `float deg` | required | rotation from flat, magnitude below 180. |
| `k_factor` | `float >=0 <=1` | required | neutral-axis depth from inside divided by thickness. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `allowance_mm` | mm | scalar | neutral-axis arc length |
| `deduction_mm` | mm | scalar | subtract from sum of outside leg lengths |
| `outside_setback_mm` | mm | scalar | outside tangent setback on each leg |

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai calc.bend_allowance --json -` send just `params` on stdin.

```json
{
  "op": "calc.bend_allowance",
  "params": {
    "angle_deg": 90,
    "k_factor": 0.33,
    "radius_mm": 1,
    "thickness_mm": 1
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
    "allowance_mm": 2.089,
    "deduction_mm": 1.911,
    "outside_setback_mm": 2
  },
  "method": "analytic",
  "ok": true,
  "op": "calc.bend_allowance@1.0.0",
  "summary": "allowance_mm 2.089, deduction_mm 1.911, outside_setback_mm 2"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `allowance_mm` | 2.0892 | 0.0001 |
| `outside_setback_mm` | 2 | 1e-08 |

## Verification

- [`tests/ops/calc/test_formulas.py::test_bend`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_formulas.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.bend_allowance --format json`
