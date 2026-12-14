# cam.contour

Contour toolpath along the outline of a part, offset by the tool radius.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `toolpath`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `tool` | `ProfileRef` | required | tool profile (tool:<id>: d_mm, type). |
| `depth_mm` | `float mm >0` | required | cutting depth from the top. |
| `side` | `outside\|inside` | `"outside"` | outside cuts around the part, inside along its inner outline. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `path_length_mm` | mm | scalar | length of the tool-centre path |

## Interpretation

Produces a toolpath model (process cnc). Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

outside a 50 x 30 rectangle the centre path of a d6 tool is 2 (50 + 30) + 2 pi 3

```json
{
  "expect": {
    "path_length_mm": [
      178.84955592153875,
      1e-06
    ]
  },
  "params": {
    "depth_mm": 10,
    "model": "fixture:box:x_mm=50,y_mm=30,z_mm=10",
    "side": "outside",
    "tool": "tool:endmill_6"
  }
}
```

[Related operations](../capabilities.md#cam) · [Agent guide](../agent-guide.md) · `cadforai describe cam.contour --format json`
