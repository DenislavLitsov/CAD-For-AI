# nest.rect

Nest parts by their bounding rectangles on sheets (guillotine or shelf packing).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `parts` | `list[ModelRef]` | required | the parts (flat outlines, or solids by their footprint); repeat a ref for several copies. |
| `sheet_mm` | `tuple[float, float] mm` | required | sheet size (x, y). |
| `gap_mm` | `float mm >=0` | `0` | clearance between parts and to the sheet edge. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `placed` | count | scalar | parts placed |
| `sheets` | count | scalar | sheets used |
| `utilisation_ratio` | ratio | scalar | part area over the area of the sheets used |

## Interpretation

Produces a flat model with one layer per sheet. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

4 squares of 50 x 50 fill a 100 x 100 sheet: 4 x 2500 / 10000 = 1.0

```json
{
  "expect": {
    "placed": [
      4,
      0.0
    ],
    "sheets": [
      1,
      0.0
    ],
    "utilisation_ratio": [
      1.0,
      1e-09
    ]
  },
  "params": {
    "gap_mm": 0,
    "parts": [
      "fixture:box:x_mm=50,y_mm=50,z_mm=3",
      "fixture:box:x_mm=50,y_mm=50,z_mm=3",
      "fixture:box:x_mm=50,y_mm=50,z_mm=3",
      "fixture:box:x_mm=50,y_mm=50,z_mm=3"
    ],
    "sheet_mm": [
      100,
      100
    ]
  }
}
```

[Related operations](../capabilities.md#nest) · [Agent guide](../agent-guide.md) · `cadforai describe nest.rect --format json`
