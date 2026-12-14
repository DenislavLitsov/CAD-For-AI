# sheet.miter

Cut the corner of a flange at an angle so neighbouring flanges meet (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | a sheet-metal part. |
| `vertices` | `str` | required | the corner vertices (or the flange edge ending there) to miter. |
| `angle_deg` | `float deg` | required | miter angle from the flange's end. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `flange_area_mm2` | mm2 | scalar | area of the mitered flange |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

the 20 x 30 wall (24 outside - r 2 - t 2) mitered 45 deg at one end loses 20 x 20 / 2 = 200

```json
{
  "expect": {
    "flange_area_mm2": [
      400.0,
      1e-06
    ]
  },
  "params": {
    "angle_deg": 45,
    "model": "fixture:part_sheet_l:a_mm=30,b_mm=24,w_mm=30",
    "vertices": "fl.edge[tip]"
  }
}
```

[Related operations](../capabilities.md#sheet) · [Agent guide](../agent-guide.md) · `cadforai describe sheet.miter --format json`
