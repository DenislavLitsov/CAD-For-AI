# draw.sheet

Place a technical drawing on a landscape ISO A sheet with a title block.

**Stable** · version 0.1.0

Accepted model kinds include flat, sketch.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `target` | `FlatIn` | required | the drawing (draw.views, draw.section, ...). |
| `size` | `A4\|A3\|A2\|A1\|A0` | `"A3"` | sheet size, landscape. |
| `title` | `str` | `""` | text of the title block. |
| `scale` | `float \| None` | `null` | drawing scale; None picks the largest standard scale that fits. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the name of target with -sheet added) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `sheet_mm` | mm | vec2 | sheet size, landscape (width, height) |
| `scale` | factor | scalar | drawing scale chosen or given |

## Interpretation

Uses the largest fitting 1, 2 or 5 times a power of ten up to 50. Existing view scales are accounted for.
Dimension the drawing before placing it on paper. An explicit scale must fit.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_GEOM_EMPTY`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_KERNEL_MISMATCH`, `E_TOO_LARGE`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`.

## Example 1

ISO 216: A3 is 420 x 297 mm, landscape, whatever the drawing

Pass this object to the MCP tool `cad_call`. For `cadforai draw.sheet --json -` send just `params` on stdin.

```json
{
  "op": "draw.sheet",
  "params": {
    "size": "A3",
    "target": "fixture:flat_square"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "scale": 2,
    "sheet_mm": [
      420,
      297
    ]
  },
  "method": "analytic",
  "models": {
    "out": "flat_square-sheet@v1"
  },
  "ok": true,
  "op": "draw.sheet@0.1.0",
  "summary": "A3 landscape, 420 x 297 mm, scale 2:1"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `sheet_mm[0]` | 420.0 | 4.2e-07 |
| `sheet_mm[1]` | 297.0 | 2.97e-07 |

## Verification

- [`tests/ops/draw/test_sheets.py::test_sheet`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_sheets.py)
- [`tests/ops/draw/test_sheets.py::test_scale`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_sheets.py)

[Related operations](../capabilities.md#draw) · [Agent guide](../agent-guide.md) · `cadforai describe draw.sheet --format json`
