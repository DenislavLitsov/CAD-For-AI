# arch.wall

A wall along a centre-line polyline, mitred at the corners.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path_mm` | `list[tuple[float, float]]` | required | centre line of the wall in plan (x, y). |
| `height_mm` | `float mm >0` | required | wall height from z = 0. |
| `thickness_mm` | `float mm >0` | required | wall thickness, centred on the path. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | wall volume |
| `length_mm` | mm | scalar | length of the wall's centre line |

## Interpretation

Produces a B-rep solid. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a straight wall: 1000 x 200 x 2500 = 5.0e8 mm3

```json
{
  "expect": {
    "length_mm": [
      1000.0,
      1e-09
    ],
    "volume_mm3": [
      500000000.0,
      1e-09
    ]
  },
  "params": {
    "height_mm": 2500,
    "path_mm": [
      [
        0,
        0
      ],
      [
        1000,
        0
      ]
    ],
    "thickness_mm": 200
  }
}
```

[Related operations](../capabilities.md#arch) · [Agent guide](../agent-guide.md) · `cadforai describe arch.wall --format json`
