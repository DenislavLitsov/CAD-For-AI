# std.trapezoidal

Make a metric trapezoidal external thread.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `any`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `spec` | `str` | `"Tr8x2"` | thread designation with nominal diameter and pitch. |
| `length_mm` | `float mm >0` | `50` | threaded length. |
| `kernel` | `mesh\|brep` | `"mesh"` | mesh or B-rep output. |
| `hand` | `right\|left` | `"right"` | right for positive lead, left for negative. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `lead_mm` | mm | scalar | signed advance per turn |
| `turns` | factor | scalar | turn count along the specified length |
| `clearance_mm` | mm | scalar | basic crest clearance |
| `d_mm` | mm | scalar | major diameter |
| `pitch_mm` | mm | scalar | axial thread pitch |
| `d2_mm` | mm | scalar | pitch diameter |
| `d3_mm` | mm | scalar | minor diameter of the external thread |

## Interpretation

Single-start 30-degree profile with flat root and crest. Nominal diameters follow the basic profile.
No fit class, runout or fillet. Diameter and pitch are explicit, independent of catalogue availability.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_TOO_LARGE`, `E_DEP_MISSING`, `E_GEOM_OP_FAILED`.

## Example 1

ISO 2904, basic pitch diameter d2 = d - P / 2 = 8 - 2 / 2 mm

Pass this object to the MCP tool `cad_call`. For `cadforai std.trapezoidal --json -` send just `params` on stdin.

```json
{
  "op": "std.trapezoidal",
  "params": {
    "spec": "Tr8x2"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.06821736206135262
  },
  "data": {
    "clearance_mm": 0.25,
    "d2_mm": 7,
    "d3_mm": 5.5,
    "d_mm": 8,
    "lead_mm": 2,
    "pitch_mm": 2,
    "turns": 25
  },
  "method": "tess",
  "models": {
    "out": "trapezoidal1@v1"
  },
  "ok": true,
  "op": "std.trapezoidal@1.0.0",
  "summary": "d2_mm 7, d_mm 8, pitch_mm 2"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `d_mm` | 8 | 8e-06 |
| `pitch_mm` | 2 | 2e-06 |
| `d2_mm` | 7 | 7e-06 |

## Verification

- [`tests/ops/std/test_stock.py::test_trapezoid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_stock.py)
- [`tests/ops/std/test_stock.py::test_bad_input`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_stock.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.trapezoidal --format json`
