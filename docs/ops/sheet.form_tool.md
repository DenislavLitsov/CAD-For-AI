# sheet.form_tool

Press a forming tool (dimple, louver, emboss) into a sheet face at positions (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | a sheet-metal part. |
| `face` | `OneFace` | required | the planar sheet face. |
| `tool` | `dimple\|louver\|emboss` | required | dimple, louver or emboss. |
| `at_mm` | `list[tuple[float, float]]` | required | tool centres in the face frame (as part.hole). |
| `depth_mm` | `float mm >0` | required | forming depth. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `features` | count | scalar | formed features |
| `volume_mm3` | mm3 | scalar | metal volume after forming |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a 10 x 10 emboss 1 deep on 1 mm sheet keeps the metal volume (forming conserves area x t) within 1 %

```json
{
  "expect": {
    "volume_mm3": [
      1600.0,
      0.01
    ]
  },
  "params": {
    "at_mm": [
      [
        0,
        0
      ]
    ],
    "depth_mm": 1,
    "face": "base.face",
    "model": "fixture:part_sheet_flat:w_mm=40,h_mm=40,t_mm=1",
    "tool": "emboss"
  }
}
```

[Related operations](../capabilities.md#sheet) · [Agent guide](../agent-guide.md) · `cadforai describe sheet.form_tool --format json`
