# calc.pin

Estimate shear and bearing stress on a loaded pin (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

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
| `shear_stress_mpa` | mpa | scalar | mean shear stress across the pin sections |
| `bearing_stress_mpa` | mpa | scalar | mean bearing stress on the projected contact area when thickness is known |
| `utilisation_ratio` | ratio | scalar | stress relative to the material limit when material is given |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

single shear, 4 F / (pi d^2) = 400 / (25 pi) MPa

```json
{
  "expect": {
    "shear_stress_mpa": [
      5.09295817894,
      1e-06
    ]
  },
  "params": {
    "d_mm": 5,
    "load_n": 100
  }
}
```

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.pin --format json`
