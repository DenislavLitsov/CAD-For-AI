# calc.plate

Estimate small deflections and bending stress under uniform plate pressure.

**Stable** · version 1.3.0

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
| `solver` | `auto\|table\|levy` | `"auto"` | auto uses Levy for supported rectangles. Table reproduces prior rectangular estimates. |
| `stress_limit_mpa` | `float mpa \| None` | `null` | optional positive limit on the estimated bending stress magnitude. |
| `deflection_limit_mm` | `float mm >0 \| None` | `null` | optional positive limit on centre displacement magnitude. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `max_deflection_mm` | mm | scalar | center deflection magnitude |
| `max_stress_mpa` | mpa | scalar | peak surface bending stress magnitude |
| `solution` | enum | scalar | levy series, roark table interpolation or kirchhoff circular solution |
| `deflection_ratio` | ratio | scalar | centre displacement / thickness |
| `thickness_ratio` | ratio | scalar | thickness / shorter span or full diameter |
| `large_deflection` | bool | scalar | displacement exceeds half the plate thickness |
| `thick_plate` | bool | scalar | thickness exceeds a tenth of the reference span |
| `pressure_limit_mpa` | mpa | scalar | smallest pressure magnitude at a supplied or model limit |
| `governing_limit` | enum | scalar | stress, deflection or small_deflection at the pressure limit |
| `pressure_margin_mpa` | mpa | scalar | limiting pressure magnitude less applied magnitude |

## Interpretation

Uniform pressure on thin plates. Fixed rectangles use interpolated Roark coefficients.
Deflection above half the thickness or thickness above a tenth of span gives incomplete.
Given limits, invert the linear formulas up to the small-deflection boundary. No limiting
pressure is inferred for a thick plate or for an auxetic simply supported rectangle.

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
    "deflection_ratio": 0.03961,
    "large_deflection": false,
    "max_deflection_mm": 0.07922,
    "max_stress_mpa": 7.183,
    "solution": "levy",
    "thick_plate": false,
    "thickness_ratio": 0.02
  },
  "method": "estimate",
  "ok": true,
  "op": "calc.plate@1.3.0",
  "summary": "max_deflection_mm 0.07922, max_stress_mpa 7.183, solution levy"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `max_deflection_mm` | 0.07921588 | 1e-07 |
| `max_stress_mpa` | 7.182957 | 1e-06 |

## Example 2

a 2.4 to 1 rectangle evaluated without table interpolation

Pass this object to the MCP tool `cad_call`. For `cadforai calc.plate --json -` send just `params` on stdin.

```json
{
  "op": "calc.plate",
  "params": {
    "a_mm": 100,
    "b_mm": 240,
    "case": "ss_rect_uniform",
    "e_mpa": 70000,
    "pressure_mpa": 0.01,
    "t_mm": 2
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `max_deflection_mm` | 0.22004303 | 1e-07 |
| `max_stress_mpa` | 16.682922 | 1e-06 |

## Example 3

At 0.02 MPa this clamped disk exceeds the supplied bending limit.

Pass this object to the MCP tool `cad_call`. For `cadforai calc.plate --json -` send just `params` on stdin.

```json
{
  "op": "calc.plate",
  "params": {
    "a_mm": 50,
    "case": "fixed_circ_uniform",
    "deflection_limit_mm": 0.1,
    "e_mpa": 70000,
    "pressure_mpa": 0.02,
    "stress_limit_mpa": 7.5,
    "t_mm": 2
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `pressure_limit_mpa` | 0.016 | 1e-10 |
| `governing_limit` | stress | 0 |
| `pressure_margin_mpa` | -0.004 | 1e-10 |

## Verification

- [`tests/ops/calc/test_sections.py::test_plate`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_sections.py)
- [`tests/ops/calc/test_reference_models.py::test_supported_rectangle_against_navier`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_reference_models.py)
- [`tests/ops/calc/test_reference_models.py::test_circular_stress_from_edge_conditions`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_reference_models.py)
- [`tests/ops/calc/test_mechanical_envelopes.py::test_thin_plate_assumptions_follow_the_short_span_or_diameter`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical_envelopes.py)
- [`tests/ops/calc/test_design_limits.py::test_pressure_limits_from_linearity`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_design_limits.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.plate --format json`
