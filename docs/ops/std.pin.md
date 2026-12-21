# std.pin

Make a standard cylindrical locating pin.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `standard` | `str` | `"ISO2338"` | pin standard designation. |
| `d_mm` | `float mm >0` | `4` | nominal diameter. |
| `length_mm` | `float mm >0` | `20` | nominal pin length. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `chamfer_mm` | mm | scalar | axial allowance for each chamfer |
| `end_d_mm` | mm | scalar | diameter at each end |
| `shank_mm` | mm | scalar | length at full diameter |
| `source` | str | scalar | pin reference |
| `volume_mm3` | mm3 | scalar | pin volume after end treatments |

## Interpretation

Both ends have 15-degree chamfers. Nominal geometry only. Specify a tolerance and mating fit separately.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_SCHEMA_INVALID`, `E_GEOM_OP_FAILED`.

## Example 1

cylinder volume pi x 4^2 x 20 / 4 mm3 with 2 percent allowance for end chamfers

Pass this object to the MCP tool `cad_call`. For `cadforai std.pin --json -` send just `params` on stdin.

```json
{
  "op": "std.pin",
  "params": {
    "d_mm": 4,
    "length_mm": 20,
    "standard": "ISO2338"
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
    "chamfer_mm": 0.63,
    "end_d_mm": 3.662,
    "shank_mm": 18.74,
    "source": "Make AG DIN EN ISO 2338",
    "volume_mm3": 249.98
  },
  "method": "tess",
  "models": {
    "out": "pin1@v1"
  },
  "ok": true,
  "op": "std.pin@1.0.0",
  "summary": "volume_mm3 249.98, chamfer_mm 0.63, end_d_mm 3.662"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 251.327412287 | 5.02654824574 |

## Verification

- [`tests/ops/std/test_stock.py::test_pin`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_stock.py)
- [`tests/ops/std/test_stock.py::test_bad_input`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_stock.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.pin --format json`
