# gen.cable_clip

A snap-in clip that holds a round cable (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `cable_d_mm` | `float mm >0` | required | cable diameter. |
| `wall_mm` | `float mm >0` | `1.5` | wall thickness of the ring. |
| `width_mm` | `float mm >0` | `8` | width along the cable. |
| `clearance_mm` | `float mm >=0` | `0.2` | radial room round the cable. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `inner_d_mm` | mm | scalar | inner diameter of the clip |
| `volume_mm3` | mm3 | scalar | volume of the clip |

## Interpretation

An open ring with an opening slightly narrower than the cable and a flat foot with a screw hole.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

inner diameter = cable d + 2 clearance = 6 + 2 x 0.2 = 6.400

```json
{
  "expect": {
    "inner_d_mm": [
      6.4,
      1e-09
    ]
  },
  "params": {
    "cable_d_mm": 6,
    "clearance_mm": 0.2
  }
}
```

[Related operations](../capabilities.md#gen) · [Agent guide](../agent-guide.md) · `cadforai describe gen.cable_clip --format json`
