# calc.weld

Calculate the throat and mean shear stress of a straight weld (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `kind` | `fillet\|butt` | required | equal-leg fillet or full-penetration butt weld. |
| `leg_mm` | `float mm >0` | required | fillet leg or joined thickness for a butt weld. |
| `length_mm` | `float mm >0` | required | effective loaded length. |
| `load_n` | `float n` | required | total shear force. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `throat_mm` | mm | scalar | effective throat of the weld |
| `shear_stress_mpa` | mpa | scalar | average shear stress on the throat area |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

equal legs give throat a = 5 / sqrt(2) mm and shear stress 10000 / (100 a) MPa

```json
{
  "expect": {
    "shear_stress_mpa": [
      28.2842712475,
      0.0001
    ],
    "throat_mm": [
      3.53553390593,
      0.0001
    ]
  },
  "params": {
    "kind": "fillet",
    "leg_mm": 5,
    "length_mm": 100,
    "load_n": 10000
  }
}
```

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.weld --format json`
