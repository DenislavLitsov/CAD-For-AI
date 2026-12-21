# std.oring_groove

Size an O-ring groove or calculate squeeze at a specified depth.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `id_mm` | `float mm >0` | required | free inside diameter of the ring. |
| `cs_mm` | `float mm >0` | required | free cross-section diameter. |
| `kind` | `static_radial\|dynamic_radial\|face` | `"static_radial"` | seal location and motion. |
| `depth_mm` | `float mm >0 \| None` | `null` | groove depth to evaluate, otherwise selected by seal type. |
| `target_fill_pct` | `float pct` | `75` | design volume fill between zero and 100. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `fill_pct` | pct | scalar | free ring volume as a percentage of the gland volume |
| `mean_d_mm` | mm | scalar | assumed mean diameter |
| `ring_volume_mm3` | mm3 | scalar | free ring volume |
| `groove_volume_mm3` | mm3 | scalar | rectangular gland volume |
| `groove_width_mm` | mm | scalar | groove width |
| `groove_depth_mm` | mm | scalar | groove depth |
| `squeeze_pct` | pct | scalar | compression as a percentage of the free cross-section |

## Interpretation

Assumes an unchanged mean diameter, rectangular gland and no swelling. Defaults use 20, 12 and 25 percent
squeeze for static radial, dynamic radial and face seals. A pass establishes positive squeeze only.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

100 (2 - 1.5) / 2 = 25 percent compression

Pass this object to the MCP tool `cad_call`. For `cadforai std.oring_groove --json -` send just `params` on stdin.

```json
{
  "op": "std.oring_groove",
  "params": {
    "cs_mm": 2,
    "depth_mm": 1.5,
    "id_mm": 20
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-10
  },
  "checks": {
    "cols": [
      "id",
      "status",
      "value",
      "limit",
      "margin"
    ],
    "rows": [
      [
        "std.squeeze_pct",
        "pass",
        25,
        0,
        25
      ]
    ]
  },
  "data": {
    "fill_pct": 75,
    "groove_depth_mm": 1.5,
    "groove_volume_mm3": 289.51,
    "groove_width_mm": 2.793,
    "mean_d_mm": 22,
    "ring_volume_mm3": 217.13,
    "squeeze_pct": 25
  },
  "method": "analytic",
  "ok": true,
  "op": "std.oring_groove@1.0.0",
  "summary": "PASS std.squeeze_pct 25 pct",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `groove_depth_mm` | 1.5 | 1.5e-06 |
| `squeeze_pct` | 25 | 2.4999999999999998e-05 |

## Verification

- [`tests/ops/std/test_stock.py::test_squeeze`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_stock.py)
- [`tests/ops/std/test_stock.py::test_bad_input`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_stock.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.oring_groove --format json`
