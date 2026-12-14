# fit.gdt_stack

Combine dimensional and geometric tolerances in a linear stack (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `chain` | `list[dict]` | required | dimension links as in fit.stackup or position links with position_d_mm, the diameter of the tolerance zone. A position link contributes its radius along the stack. |
| `method` | `worst\|rss` | `"worst"` | worst case or root sum of squares. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `min_mm` | mm | scalar | lower limit of the stack |
| `max_mm` | mm | scalar | upper limit of the stack |
| `range_mm` | mm | scalar | upper limit minus lower limit |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

worst case at nominal 20 mm, each side adds 0.1 + 0.1 + 0.2 / 2 = 0.3 mm

```json
{
  "expect": {
    "max_mm": [
      20.3,
      1e-06
    ],
    "min_mm": [
      19.7,
      1e-06
    ],
    "range_mm": [
      0.6,
      1e-06
    ]
  },
  "params": {
    "chain": [
      {
        "minus_mm": 0.1,
        "name": "a",
        "nominal_mm": 10,
        "plus_mm": 0.1
      },
      {
        "minus_mm": 0.1,
        "name": "b",
        "nominal_mm": 10,
        "plus_mm": 0.1
      },
      {
        "name": "position",
        "position_d_mm": 0.2
      }
    ]
  }
}
```

[Related operations](../capabilities.md#fit) · [Agent guide](../agent-guide.md) · `cadforai describe fit.gdt_stack --format json`
