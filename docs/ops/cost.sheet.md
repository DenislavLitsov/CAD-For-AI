# cost.sheet

Cost of a sheet part: blank material by mass plus cut length.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the sheet part. |
| `sheet` | `ProfileRef` | required | sheet profile (thickness_mm, material). |
| `price_money_per_kg` | `float money_per_kg` | required | sheet price. |
| `cut_money_per_m` | `float money_per_m` | required | cutting price per metre of cut. |
| `mass_g` | `float g \| None` | `null` | blank mass when known; else from the flat pattern and the sheet's material. |
| `cut_length_m` | `float m \| None` | `null` | cut length when known; else from the flat pattern's outlines. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `cost_money` | money | scalar | blank material plus cutting |
| `mass_g` | g | scalar | blank mass |
| `cut_length_m` | m | scalar | cut path length |

## Interpretation

A mass or cut length the provider derives itself warns W_ESTIMATE when it is an estimate, and method and
accuracy say how it was found. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a 1 kg blank at 2 per kg plus 1.5 m of cut at 1 per m: 1 x 2 + 1.5 x 1 = 3.5

```json
{
  "expect": {
    "cost_money": [
      3.5,
      1e-09
    ],
    "cut_length_m": [
      1.5,
      1e-09
    ],
    "mass_g": [
      1000.0,
      1e-09
    ]
  },
  "params": {
    "cut_length_m": 1.5,
    "cut_money_per_m": 1,
    "mass_g": 1000,
    "model": "fixture:box:x_mm=100,y_mm=100,z_mm=1,kernel=brep",
    "price_money_per_kg": 2,
    "sheet": "sheet:steel_1mm"
  }
}
```

[Related operations](../capabilities.md#cost) · [Agent guide](../agent-guide.md) · `cadforai describe cost.sheet --format json`
