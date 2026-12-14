# check.thermoform

Vacuum-forming check: areal draw ratio against the blank and the thinnest formed wall.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the mould (the formed shape). |
| `sheet_mm` | `tuple[float, float] mm` | required | the blank's size in x and y. |
| `draw_ratio_max` | `float` | `3.0` | the largest areal draw ratio the sheet takes. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `draw_ratio` | ratio | scalar | areal draw ratio: formed area / blank area |
| `min_thickness_ratio` | ratio | scalar | thinnest formed wall / sheet thickness |

## Interpretation

Thickness thins by the local draw. Reserved contract: plugins implement it.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a 100 x 100 x 50 box mould from a 100 x 100 blank: (100^2 + 4 x 100 x 50) / 100^2 = 3.0

```json
{
  "expect": {
    "draw_ratio": [
      3.0,
      1e-06
    ]
  },
  "params": {
    "model": "fixture:box:x_mm=100,y_mm=100,z_mm=50",
    "sheet_mm": [
      100,
      100
    ]
  }
}
```

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.thermoform --format json`
