# arch.scale_for_print

Scale a building model for printing and thicken walls that end up too thin.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the building model in millimetres. |
| `scale_ratio` | `float ratio` | required | model scale (0.01 for 1:100). |
| `min_wall_mm` | `float mm >0` | required | thinnest printable wall after scaling. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `thickened_walls` | count | scalar | walls thickened to min_wall_mm after scaling |
| `min_wall_mm` | mm | scalar | thinnest wall of the scaled model |

## Interpretation

Produces a mesh. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a 200 mm wall at 1:100 is 200 x 0.01 = 2.0 mm, thickened to the 2.4 mm minimum

```json
{
  "expect": {
    "min_wall_mm": [
      2.4,
      1e-06
    ],
    "thickened_walls": [
      1,
      0.0
    ]
  },
  "params": {
    "min_wall_mm": 2.4,
    "model": "fixture:box:x_mm=5000,y_mm=200,z_mm=2500",
    "scale_ratio": 0.01
  }
}
```

[Related operations](../capabilities.md#arch) · [Agent guide](../agent-guide.md) · `cadforai describe arch.scale_for_print --format json`
