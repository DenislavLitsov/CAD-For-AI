# cam.pocket

Pocket toolpath clearing the region of one face down to a depth.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `toolpath`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `face` | `OneFace` | required | the face whose outline bounds the pocket (its region is cleared). |
| `tool` | `ProfileRef` | required | tool profile (tool:<id>: d_mm, type). |
| `stepover_mm` | `float mm >0` | required | distance between neighbouring passes. |
| `depth_mm` | `float mm >0` | required | pocket depth below the face. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `removed_mm3` | mm3 | scalar | material volume the pocket toolpath removes |
| `min_wall_distance_mm` | mm | scalar | smallest distance from a tool centre to the pocket wall |

## Interpretation

Inside corners keep the tool radius. Produces a toolpath model (process cnc). Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a 20 x 20 x 5 pocket cut with a d6 tool leaves r3 corners: (400 - 4 x 9 (1 - pi/4)) x 5

```json
{
  "expect": {
    "min_wall_distance_mm": [
      3.0,
      1e-09
    ],
    "removed_mm3": [
      1961.3716694115408,
      1e-06
    ]
  },
  "params": {
    "depth_mm": 5,
    "face": "box.top",
    "model": "fixture:box:x_mm=20,y_mm=20,z_mm=5",
    "stepover_mm": 2.5,
    "tool": "tool:endmill_6"
  }
}
```

[Related operations](../capabilities.md#cam) · [Agent guide](../agent-guide.md) · `cadforai describe cam.pocket --format json`
