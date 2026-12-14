# gen.grid_bin

A storage bin sized in grid units for a modular base plate (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `units_x` | `int` | required | grid units along x. |
| `units_y` | `int` | required | grid units along y. |
| `units_z` | `int` | required | height units. |
| `grid_mm` | `float mm >0` | `42` | grid pitch. |
| `height_unit_mm` | `float mm >0` | `7` | height of one unit. |
| `clearance_mm` | `float mm >=0` | `0.5` | total play per side pair (the footprint is n x grid - clearance). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `outer_mm` | mm | vec3 | outer size x, y, z |
| `volume_mm3` | mm3 | scalar | volume of the bin |

## Interpretation

A generic modular grid (no specific commercial system's profile is copied).

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

footprint = n x grid - clearance: 2 x 42 - 0.5 = 83.5 and 1 x 42 - 0.5 = 41.5

```json
{
  "expect": {
    "outer_mm[0]": [
      83.5,
      1e-09
    ],
    "outer_mm[1]": [
      41.5,
      1e-09
    ]
  },
  "params": {
    "units_x": 2,
    "units_y": 1,
    "units_z": 3
  }
}
```

[Related operations](../capabilities.md#gen) · [Agent guide](../agent-guide.md) · `cadforai describe gen.grid_bin --format json`
