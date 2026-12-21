# std.key

Select and model a parallel key for a shaft.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `shaft_d_mm` | `float mm >0` | required | nominal shaft diameter. |
| `standard` | `str` | `"DIN6885A"` | parallel key standard and form. |
| `length_mm` | `float mm >0 \| None` | `null` | key length, default selected from the standard. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `t2_mm` | mm | scalar | depth of the hub keyway |
| `length_mm` | mm | scalar | overall length including rounded ends |
| `volume_mm3` | mm3 | scalar | key volume |
| `source` | str | scalar | key dimension reference |
| `b_mm` | mm | scalar | key width |
| `h_mm` | mm | scalar | key height |
| `t1_mm` | mm | scalar | depth of the shaft keyway |

## Interpretation

Form A has two rounded ends. The selected catalogue length can be overridden. Size the key for torque separately.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_SCHEMA_INVALID`, `E_GEOM_OP_FAILED`.

## Example 1

DIN 6885 form A, 17 < shaft diameter <= 22 mm, 6 x 6 mm key and 3.5 mm shaft keyway

Pass this object to the MCP tool `cad_call`. For `cadforai std.key --json -` send just `params` on stdin.

```json
{
  "op": "std.key",
  "params": {
    "shaft_d_mm": 20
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
    "b_mm": 6,
    "h_mm": 6,
    "length_mm": 20,
    "source": "Elesa+Ganter DIN 6885/1 and Ganter form A",
    "t1_mm": 3.5,
    "t2_mm": 2.8,
    "volume_mm3": 673.58
  },
  "method": "tess",
  "models": {
    "out": "key1@v1"
  },
  "ok": true,
  "op": "std.key@1.0.0",
  "summary": "b_mm 6, h_mm 6, t1_mm 3.5"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `b_mm` | 6 | 0 |
| `h_mm` | 6 | 0 |
| `t1_mm` | 3.5 | 0.0 |

## Verification

- [`tests/ops/std/test_stock.py::test_key`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_stock.py)
- [`tests/ops/std/test_stock.py::test_bad_input`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_stock.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.key --format json`
