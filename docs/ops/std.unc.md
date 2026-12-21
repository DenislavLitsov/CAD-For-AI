# std.unc

Make a Unified National Coarse thread and report the dimensions in mm.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `any`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `size` | `str` | `"1/4-20"` | inch designation with threads per inch. |
| `length_mm` | `float mm >0` | `20` | threaded length. |
| `kernel` | `mesh\|brep` | `"mesh"` | mesh or B-rep output. |
| `hand` | `right\|left` | `"right"` | right for positive lead, left for negative. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `lead_mm` | mm | scalar | signed advance per turn |
| `turns` | factor | scalar | turn count along the specified length |
| `d3_mm` | mm | scalar | diameter at rounded root |
| `threads_per_inch` | count | scalar | threads per inch |
| `d_mm` | mm | scalar | major diameter |
| `pitch_mm` | mm | scalar | axial thread pitch |
| `d2_mm` | mm | scalar | pitch diameter |

## Interpretation

Basic 60-degree round-root external thread. Use a coarse designation such as #10-24 or 1/4-20.
No class allowance, runout or chamfer. Compare fit tolerances separately.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_TOO_LARGE`, `E_DEP_MISSING`, `E_GEOM_OP_FAILED`, `E_SCHEMA_INVALID`.

## Example 1

one inch = 25.4 mm, diameter = 25.4 / 4 and pitch = 25.4 / 20

Pass this object to the MCP tool `cad_call`. For `cadforai std.unc --json -` send just `params` on stdin.

```json
{
  "op": "std.unc",
  "params": {
    "size": "1/4-20"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.03607046969128967
  },
  "data": {
    "d2_mm": 5.525,
    "d3_mm": 4.792,
    "d_mm": 6.35,
    "lead_mm": 1.27,
    "pitch_mm": 1.27,
    "threads_per_inch": 20,
    "turns": 15.75
  },
  "method": "tess",
  "models": {
    "out": "unc1@v1"
  },
  "ok": true,
  "op": "std.unc@1.0.0",
  "summary": "d_mm 6.35, pitch_mm 1.27, d2_mm 5.525"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `d_mm` | 6.35 | 6.349999999999999e-06 |
| `pitch_mm` | 1.27 | 1.27e-06 |

## Verification

- [`tests/ops/std/test_stock.py::test_unc`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_stock.py)
- [`tests/ops/std/test_stock.py::test_bad_input`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_stock.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.unc --format json`
