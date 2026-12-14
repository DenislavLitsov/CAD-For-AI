# sketch.spline_fit

Fit a smooth spline through measured or digitised points, within a tolerance.

**Reserved interface. A provider is required before this operation can run.** · version 0.1.0

Creates geometry from input parameters.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `points_mm` | `list[tuple[float, float]]` | required | the points in order. |
| `tol_mm` | `float mm >0` | `0.01` | largest allowed deviation of a point from the spline. |
| `closed` | `bool` | `false` | fit a closed (periodic) spline. |
| `plane` | `PlaneSpec` | `"xy"` | xy, yz, xz, plane:z=5 or <model>::plane(<face>). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `max_dev_mm` | mm | scalar | largest distance from a given point to the fitted spline |
| `control_points` | count | scalar | control points of the fitted spline |
| `length_mm` | mm | scalar | length of the fitted spline |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

4 collinear points: a line fits exactly; length sqrt(3^2 + 6^2) = 6.7082

```json
{
  "expect": {
    "length_mm": [
      6.708,
      0.001
    ],
    "max_dev_mm": [
      0.0,
      1e-06
    ]
  },
  "params": {
    "points_mm": [
      [
        0,
        1
      ],
      [
        1,
        3
      ],
      [
        2,
        5
      ],
      [
        3,
        7
      ]
    ]
  }
}
```

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.spline_fit --format json`
