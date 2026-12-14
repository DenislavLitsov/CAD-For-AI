# cost.fdm

Cost of an FDM print: filament by mass plus printer time.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part. |
| `printer` | `ProfileRef` | required | printer profile. |
| `material` | `ProfileRef` | required | material profile (density_g_cm3). |
| `price_money_per_kg` | `float money_per_kg` | required | filament price. |
| `rate_money_per_h` | `float money_per_h` | required | machine rate. |
| `mass_g` | `float g \| None` | `null` | printed mass when known (from a slice); else estimated. |
| `time_h` | `float h \| None` | `null` | print time when known (from a slice); else estimated. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `cost_money` | money | scalar | material plus machine time |
| `mass_g` | g | scalar | printed mass |
| `time_h` | h | scalar | print time |

## Interpretation

An estimated mass or time warns W_ESTIMATE, and method and accuracy say how it was estimated. Reserved
contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

100 g at 25 per kg plus 2 h at 1 per h: 0.1 x 25 + 2 x 1 = 4.5

```json
{
  "expect": {
    "cost_money": [
      4.5,
      1e-09
    ],
    "mass_g": [
      100.0,
      1e-09
    ],
    "time_h": [
      2.0,
      1e-09
    ]
  },
  "params": {
    "mass_g": 100,
    "material": "material:pla",
    "model": "fixture:cube",
    "price_money_per_kg": 25,
    "printer": "printer:fdm_generic_0.4",
    "rate_money_per_h": 1,
    "time_h": 2
  }
}
```

[Related operations](../capabilities.md#cost) · [Agent guide](../agent-guide.md) · `cadforai describe cost.fdm --format json`
