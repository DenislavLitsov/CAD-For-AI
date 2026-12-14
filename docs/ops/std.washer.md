# std.washer

Make a normal-series metric washer on +Z with its flat bottom at z=0.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `any`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `standard` | `str` | `"ISO7089"` | ISO7089 plain, ISO7090 with a 45 degree outer chamfer or a washer table. |
| `size` | `str` | `"M6"` | mating screw size, e.g. M6. |
| `kernel` | `brep\|mesh` | `"brep"` | B-rep or triangle mesh. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `d1_mm` | mm | scalar | bore diameter |
| `d2_mm` | mm | scalar | outer diameter |
| `h_mm` | mm | scalar | nominal thickness |

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_SCHEMA_INVALID`, `E_DEP_MISSING`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai std.washer --json -` send just `params` on stdin.

```json
{
  "op": "std.washer",
  "params": {
    "kernel": "mesh"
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
    "d1_mm": 6.4,
    "d2_mm": 12,
    "h_mm": 1.6
  },
  "method": "tess",
  "models": {
    "out": "washer1@v1"
  },
  "ok": true,
  "op": "std.washer@1.0.0",
  "summary": "ISO7089 M6 washer, 6.4 mm ID x 12 mm OD x 1.6 mm"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `d1_mm` | 6.4 | 0 |
| `d2_mm` | 12 | 0 |
| `h_mm` | 1.6 | 0 |

## Verification

- [`tests/ops/std/test_washer.py::test_washer`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_washer.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.washer --format json`
