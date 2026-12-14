# nest.true_shape

Nest parts by their true outlines on sheets, trying several rotations.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `parts` | `list[ModelRef]` | required | the parts (flat outlines, or solids by their footprint); repeat a ref for several copies. |
| `sheet_mm` | `tuple[float, float] mm` | required | sheet size (x, y). |
| `gap_mm` | `float mm >=0` | `0` | clearance between parts and to the sheet edge. |
| `rotations` | `int` | `4` | number of equally spaced rotations tried per part (4: 0, 90, 180, 270 deg). |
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

8 right triangles with legs 50 tile a 100 x 100 sheet: 8 x 1250 / 10000 = 1.0

```json
{
  "expect": {
    "placed": [
      8,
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
      "fixture:right_wedge:a_mm=50,b_mm=50,t_mm=3",
      "fixture:right_wedge:a_mm=50,b_mm=50,t_mm=3",
      "fixture:right_wedge:a_mm=50,b_mm=50,t_mm=3",
      "fixture:right_wedge:a_mm=50,b_mm=50,t_mm=3",
      "fixture:right_wedge:a_mm=50,b_mm=50,t_mm=3",
      "fixture:right_wedge:a_mm=50,b_mm=50,t_mm=3",
      "fixture:right_wedge:a_mm=50,b_mm=50,t_mm=3",
      "fixture:right_wedge:a_mm=50,b_mm=50,t_mm=3"
    ],
    "sheet_mm": [
      100,
      100
    ]
  }
}
```

[Related operations](../capabilities.md#nest) · [Agent guide](../agent-guide.md) · `cadforai describe nest.true_shape --format json`
