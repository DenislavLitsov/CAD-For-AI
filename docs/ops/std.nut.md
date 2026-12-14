# std.nut

Make a sharp-corner hex nut with a cosmetic nominal bore on +Z.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `any`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `standard` | `str` | `"ISO4032"` | ISO4032 regular, ISO4035 thin or a nut table. |
| `size` | `str` | `"M6"` | coarse size, e.g. M6. |
| `kernel` | `brep\|mesh` | `"brep"` | B-rep or triangle mesh. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `s_mm` | mm | scalar | width across flats |
| `m_mm` | mm | scalar | maximum thickness |
| `e_mm` | mm | scalar | minimum width over corners per table |
| `mass_g` | g | scalar | model volume at steel density 7.85 g/cm3 |

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_SCHEMA_INVALID`, `E_DEP_MISSING`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai std.nut --json -` send just `params` on stdin.

```json
{
  "op": "std.nut",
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
    "e_mm": 11.05,
    "m_mm": 5.2,
    "mass_g": 2.382,
    "s_mm": 10
  },
  "method": "tess",
  "models": {
    "out": "nut1@v1"
  },
  "ok": true,
  "op": "std.nut@1.0.0",
  "summary": "ISO4032 M6 hex nut, 10 mm across flats, steel 2.38 g"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `s_mm` | 10 | 0 |
| `m_mm` | 5.2 | 0 |
| `e_mm` | 11.05 | 0 |

## Verification

- [`tests/ops/std/test_nut.py::test_hex_nut`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_nut.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.nut --format json`
