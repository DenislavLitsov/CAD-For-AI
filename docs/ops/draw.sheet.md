# draw.sheet

Place a drawing on an ISO 216 sheet with a frame and a title block.

**Reserved interface. A provider is required before this operation can run.** · version 0.1.0

Creates geometry from input parameters.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `target` | `FlatIn` | required | the drawing (draw.views, draw.section, ...). |
| `size` | `A4\|A3\|A2\|A1\|A0` | `"A3"` | sheet size, landscape. |
| `title` | `str` | `""` | text of the title block. |
| `scale` | `float \| None` | `null` | drawing scale; None picks the largest standard scale that fits. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `sheet_mm` | mm | vec2 | sheet size, landscape (width, height) |
| `scale` | factor | scalar | drawing scale chosen or given |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

ISO 216: A3 is 420 x 297 mm, landscape, whatever the drawing

```json
{
  "expect": {
    "sheet_mm[0]": [
      420.0,
      1e-09
    ],
    "sheet_mm[1]": [
      297.0,
      1e-09
    ]
  },
  "params": {
    "size": "A3",
    "target": "fixture:flat_square"
  }
}
```

[Related operations](../capabilities.md#draw) · [Agent guide](../agent-guide.md) · `cadforai describe draw.sheet --format json`
