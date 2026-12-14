# std.oring_groove

Size an O-ring groove or calculate squeeze at a specified depth (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `id_mm` | `float mm >0` | required | free inside diameter of the ring. |
| `cs_mm` | `float mm >0` | required | free cross-section diameter. |
| `kind` | `static_radial\|dynamic_radial\|face` | `"static_radial"` | seal location and motion. |
| `depth_mm` | `float mm >0 \| None` | `null` | groove depth to evaluate, otherwise selected by seal type. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `groove_width_mm` | mm | scalar | groove width |
| `groove_depth_mm` | mm | scalar | groove depth |
| `squeeze_pct` | pct | scalar | compression as a percentage of the free cross-section |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

100 (2 - 1.5) / 2 = 25 percent compression

```json
{
  "expect": {
    "groove_depth_mm": [
      1.5,
      1e-06
    ],
    "squeeze_pct": [
      25,
      1e-06
    ]
  },
  "params": {
    "cs_mm": 2,
    "depth_mm": 1.5,
    "id_mm": 20
  }
}
```

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.oring_groove --format json`
