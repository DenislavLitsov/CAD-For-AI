# draw.pdf

Export a drawing to a single-page vector PDF.

**Stable** · version 0.1.0

Accepted model kinds include flat, sketch.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `target` | `FlatIn` | required | the drawing. |
| `path` | `FileOut` | required | the PDF file to write. |
| `size` | `A4\|A3` | `"A4"` | page size. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `scale` | factor | scalar | effective scale on paper |
| `pages` | count | scalar | pages written |
| `page_mm` | mm | vec2 | page size (width, height); the MediaBox is this x 72/25.4 pt |
| `bytes` | count | scalar | file size in bytes |

## Interpretation

A framed sheet keeps its physical paper size and orientation. For unframed drawings, size selects a portrait page.
Unframed drawings shrink to fit if necessary. Check scale before printing. Text uses Windows-1252.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_GEOM_EMPTY`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_KERNEL_MISMATCH`, `E_TOO_LARGE`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`, `E_PATH_OUTSIDE`.

## Example 1

an A4 drawing is 1 page of 210 x 297 mm: a MediaBox of 595.28 x 841.89 pt at 72/25.4 pt/mm

Pass this object to the MCP tool `cad_call`. For `cadforai draw.pdf --json -` send just `params` on stdin.

```json
{
  "op": "draw.pdf",
  "params": {
    "path": "out/square.pdf",
    "size": "A4",
    "target": "fixture:flat_square"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "bytes": 1427,
    "page_mm": [
      210,
      297
    ],
    "pages": 1,
    "scale": 1
  },
  "files": {
    "out": "out/square.pdf"
  },
  "method": "analytic",
  "ok": true,
  "op": "draw.pdf@0.1.0",
  "summary": "1 page, 210 x 297 mm, vector PDF"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `pages` | 1.0 | 0.0 |
| `page_mm[0]` | 210.0 | 2.1e-07 |
| `page_mm[1]` | 297.0 | 2.97e-07 |

## Verification

- [`tests/ops/draw/test_sheets.py::test_pdf`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_sheets.py)
- [`tests/ops/draw/test_sheets.py::test_pdf_path`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_sheets.py)

[Related operations](../capabilities.md#draw) · [Agent guide](../agent-guide.md) · `cadforai describe draw.pdf --format json`
