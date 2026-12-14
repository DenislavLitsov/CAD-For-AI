# draw.pdf

Write a drawing as a vector PDF.

**Reserved interface. A provider is required before this operation can run.** · version 0.1.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `target` | `FlatIn` | required | the drawing. |
| `path` | `FileOut` | required | the PDF file to write. |
| `size` | `A4\|A3` | `"A4"` | page size. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `pages` | count | scalar | pages written |
| `page_mm` | mm | vec2 | page size (width, height); the MediaBox is this x 72/25.4 pt |
| `bytes` | count | scalar | file size in bytes |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

an A4 drawing is 1 page of 210 x 297 mm: a MediaBox of 595.28 x 841.89 pt at 72/25.4 pt/mm

```json
{
  "expect": {
    "page_mm[0]": [
      210.0,
      1e-09
    ],
    "page_mm[1]": [
      297.0,
      1e-09
    ],
    "pages": [
      1.0,
      0.0
    ]
  },
  "params": {
    "path": "out/square.pdf",
    "size": "A4",
    "target": "fixture:flat_square"
  }
}
```

[Related operations](../capabilities.md#draw) · [Agent guide](../agent-guide.md) · `cadforai describe draw.pdf --format json`
