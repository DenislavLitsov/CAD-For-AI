# calc.plate

Estimate small deflections and bending stress under uniform plate pressure.

**Beta** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `case` | `ss_rect_uniform\|fixed_rect_uniform\|ss_circ_uniform\|fixed_circ_uniform` | required | ss for simply supported, fixed for clamped edges. |
| `a_mm` | `float mm >0` | required | side length or circular radius. |
| `t_mm` | `float mm >0` | required | plate thickness. |
| `pressure_mpa` | `float mpa` | required | uniform pressure. |
| `e_mpa` | `float mpa` | required | Young's modulus. |
| `b_mm` | `float mm >0 \| None` | `null` | second side of a rectangle. |
| `poisson_ratio` | `float ratio` | `0.3` | isotropic Poisson ratio. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `max_deflection_mm` | mm | scalar | center deflection magnitude |
| `max_stress_mpa` | mpa | scalar | peak surface bending stress magnitude |

## Interpretation

Thin plates. Rectangles use interpolated Roark coefficients.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_PARAM_MISSING`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai calc.plate --json -` send just `params` on stdin.

```json
{
  "op": "calc.plate",
  "params": {
    "a_mm": 100,
    "b_mm": 100,
    "case": "ss_rect_uniform",
    "e_mpa": 70000,
    "pressure_mpa": 0.01,
    "t_mm": 2
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "max_deflection_mm": 0.079,
    "max_stress_mpa": 7.18
  },
  "method": "estimate",
  "ok": true,
  "op": "calc.plate@1.0.0",
  "summary": "max_deflection_mm 0.079, max_stress_mpa 7.18"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `max_deflection_mm` | 0.0793 | 0.0001 |
| `max_stress_mpa` | 7.185 | 0.001 |

## Verification

- [`tests/ops/calc/test_sections.py::test_plate`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_sections.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.plate --format json`
