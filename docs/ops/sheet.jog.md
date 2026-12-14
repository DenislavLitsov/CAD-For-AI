# sheet.jog

Offset a strip of a sheet by two opposite bends (a Z step) along a line (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | a sheet-metal part. |
| `edge` | `EdgeSel` | required | the edge or line the jog runs along. |
| `offset_mm` | `float mm` | required | height of the step (outside). |
| `angle_deg` | `float deg` | `90` | angle of the two bends. |
| `bend_radius_mm` | `float mm >0 \| None` | `null` | inside bend radius (default: the sheet's). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `bends` | count | scalar | bends added |
| `flat_length_mm` | mm | scalar | developed length across the jog |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a jog bends material that is already there, so the developed length of the blank is kept by definition (70 - 2 BD, BD = 2 (r + t) - pi/2 (r + K t) = 1.6438, the flat of a 30/10/30 Z); the case pins the two bends and that invariant, not where the jog lies

```json
{
  "expect": {
    "bends": [
      2.0,
      0.0
    ],
    "flat_length_mm": [
      66.71238898038469,
      1e-06
    ]
  },
  "params": {
    "edge": "base.edge[e]",
    "model": "fixture:part_sheet_flat:w_mm=66.71238898,h_mm=10,t_mm=1,r_mm=1",
    "offset_mm": 10
  }
}
```

[Related operations](../capabilities.md#sheet) · [Agent guide](../agent-guide.md) · `cadforai describe sheet.jog --format json`
