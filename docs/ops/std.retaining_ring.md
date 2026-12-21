# std.retaining_ring

Make a retaining ring and return the shaft groove dimensions.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `standard` | `str` | `"DIN471"` | retaining ring standard designation. |
| `d_mm` | `float mm >0` | `10` | nominal shaft diameter. |
| `seated` | `bool` | `true` | use the groove diameter for the ring bore. False uses its free diameter. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `free_id_mm` | mm | scalar | free ring bore |
| `modeled_id_mm` | mm | scalar | modelled ring bore |
| `plier_hole_mm` | mm | scalar | minimum hole diameter |
| `source` | str | scalar | groove reference |
| `volume_mm3` | mm3 | scalar | volume of the ring model |
| `groove_d_mm` | mm | scalar | groove diameter |
| `groove_w_mm` | mm | scalar | groove width |
| `thickness_mm` | mm | scalar | ring thickness |

## Interpretation

The split band and plier ears approximate the ring envelope. Groove and free bore dimensions come from the table.
Verify edge distance, permitted expansion and load with the supplier.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_SCHEMA_INVALID`, `E_GEOM_OP_FAILED`.

## Example 1

DIN 471 row for a nominal shaft diameter of 10 mm

Pass this object to the MCP tool `cad_call`. For `cadforai std.retaining_ring --json -` send just `params` on stdin.

```json
{
  "op": "std.retaining_ring",
  "params": {
    "d_mm": 10,
    "standard": "DIN471"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.01
  },
  "data": {
    "free_id_mm": 9.3,
    "groove_d_mm": 9.6,
    "groove_w_mm": 1.1,
    "modeled_id_mm": 9.6,
    "plier_hole_mm": 1.5,
    "source": "UGATU DIN 471 and Due Emme shaft groove tables",
    "thickness_mm": 1,
    "volume_mm3": 54.76
  },
  "method": "tess",
  "models": {
    "out": "retaining_ring1@v1"
  },
  "ok": true,
  "op": "std.retaining_ring@1.0.0",
  "summary": "groove_d_mm 9.6, thickness_mm 1, groove_w_mm 1.1"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `groove_d_mm` | 9.6 | 9.6e-06 |
| `thickness_mm` | 1 | 0 |

## Verification

- [`tests/ops/std/test_stock.py::test_ring`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_stock.py)
- [`tests/ops/std/test_stock.py::test_bad_input`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_stock.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.retaining_ring --format json`
