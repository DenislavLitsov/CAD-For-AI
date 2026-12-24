# calc.pin

Estimate shear and bearing stress on a loaded pin.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `d_mm` | `float mm >0` | required | pin diameter. |
| `load_n` | `float n` | required | total transverse load. |
| `shear_planes` | `int` | `1` | number of equally loaded shear sections. |
| `thickness_mm` | `float mm >0 \| None` | `null` | effective contact thickness for the bearing stress. |
| `material` | `ProfileRef \| None` | `null` | material profile for the utilisation check. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `shear_area_mm2` | mm2 | scalar | total resisting cross section |
| `shear_equivalent_mpa` | mpa | scalar | pure shear von Mises stress |
| `yield_mpa` | mpa | scalar | yield strength used or null |
| `material_profile` | ref | scalar | effective material selection |
| `shear_stress_mpa` | mpa | scalar | mean shear stress across the pin sections |
| `bearing_stress_mpa` | mpa | scalar | mean bearing stress on the projected contact area when thickness is known |
| `utilisation_ratio` | ratio | scalar | stress relative to the material limit when material is given |

## Interpretation

Uses the larger of von Mises shear equivalent and mean bearing stress versus the selected yield.
The two stresses are separate screens. Check bending and the mating member independently.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_MISSING`, `E_PROFILE_INVALID`, `E_PROFILE_NOT_FOUND`.

## Example 1

single shear, 4 F / (pi d^2) = 400 / (25 pi) MPa

Pass this object to the MCP tool `cad_call`. For `cadforai calc.pin --json -` send just `params` on stdin.

```json
{
  "op": "calc.pin",
  "params": {
    "d_mm": 5,
    "load_n": 100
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
        "calc.pin_utilisation",
        "pass",
        0.1604,
        1,
        0.8396
      ]
    ]
  },
  "data": {
    "bearing_stress_mpa": null,
    "material_profile": "material:pla",
    "shear_area_mm2": 19.635,
    "shear_equivalent_mpa": 8.821,
    "shear_stress_mpa": 5.093,
    "utilisation_ratio": 0.1604,
    "yield_mpa": 55
  },
  "method": "analytic",
  "ok": true,
  "op": "calc.pin@1.0.0",
  "summary": "PASS calc.pin_utilisation 0.1604 ratio",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `shear_stress_mpa` | 5.09295817894 | 5.09295817894e-06 |

## Verification

- [`tests/ops/calc/test_service.py::test_pin`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_service.py)
- [`tests/ops/calc/test_service.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_service.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.pin --format json`
