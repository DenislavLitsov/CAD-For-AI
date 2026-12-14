# route.pipe

A pipe along a polyline with circular bends at the corners.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `points_mm` | `list[tuple[float, float, float]]` | required | corner points of the route. |
| `od_mm` | `float mm >0` | required | outer diameter of the pipe. |
| `bend_r_mm` | `float mm >0` | required | centre-line radius of every bend. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `length_mm` | mm | scalar | centre-line length with the bends |
| `bends` | count | scalar | number of bends |
| `min_bend_ratio` | ratio | scalar | smallest bend radius over the outer diameter |

## Interpretation

Produces the pipe solid. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

an L route 100 + 100 with one 90 deg bend of r20: 200 - 2 x 20 + pi x 20 / 2

```json
{
  "expect": {
    "bends": [
      1,
      0.0
    ],
    "length_mm": [
      191.41592653589794,
      1e-09
    ],
    "min_bend_ratio": [
      2.0,
      1e-09
    ]
  },
  "params": {
    "bend_r_mm": 20,
    "od_mm": 10,
    "points_mm": [
      [
        0,
        0,
        0
      ],
      [
        100,
        0,
        0
      ],
      [
        100,
        100,
        0
      ]
    ]
  }
}
```

[Related operations](../capabilities.md#route) · [Agent guide](../agent-guide.md) · `cadforai describe route.pipe --format json`
