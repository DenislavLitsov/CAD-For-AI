# sheet.form_tool

Press a forming tool (dimple, louver, emboss) into a sheet face at positions.

**Stable** · version 1.0.0

Requires `brep`.

Accepted model kinds include brep.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | a sheet-metal part. |
| `face` | `OneFace` | required | the planar sheet face. |
| `tool` | `dimple\|louver\|emboss` | required | dimple, louver or emboss. |
| `at_mm` | `list[tuple[float, float]]` | required | tool centres in the face frame (as part.hole). |
| `depth_mm` | `float mm >0` | required | forming depth. |
| `width_mm` | `float mm >0` | `10` | diameter or transverse tool width. |
| `length_mm` | `float mm >0 \| None` | `null` | tool length, defaults to width. Dimple requires the same width and length. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `blank_volume_mm3` | mm3 | scalar | original metal volume |
| `relief_mm3` | mm3 | scalar | metal removed in relief slots |
| `features` | count | scalar | formed features |
| `volume_mm3` | mm3 | scalar | metal volume after forming |

## Interpretation

Dimple and emboss translate a spherical or tapered cap through the thickness. A louver cuts two relief slots and bends a tongue.
Returns the formed solid. Keep the original sheet to unfold. Idealized geometry warns W_ESTIMATE.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`, `W_ESTIMATE`.

## Example 1

a 10 x 10 emboss 1 deep on 1 mm sheet keeps the metal volume (forming conserves area x t) within 1 %

Pass this object to the MCP tool `cad_call`. For `cadforai sheet.form_tool --json -` send just `params` on stdin.

```json
{
  "op": "sheet.form_tool",
  "params": {
    "at_mm": [
      [
        0,
        0
      ]
    ],
    "depth_mm": 1,
    "face": "base.face",
    "model": "fixture:part_sheet_flat:w_mm=40,h_mm=40,t_mm=1",
    "tool": "emboss"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-06
  },
  "data": {
    "blank_volume_mm3": 1600,
    "features": 1,
    "relief_mm3": 0,
    "volume_mm3": 1600
  },
  "method": "exact_brep",
  "models": {
    "out": "part_sheet_flat@v1"
  },
  "ok": true,
  "op": "sheet.form_tool@1.0.0",
  "summary": "WARN features 1, volume_mm3 1600, blank_volume_mm3 1600 (estimate)",
  "verdict": "warn",
  "warn": [
    {
      "code": "W_ESTIMATE",
      "msg": "Idealized formed solid. Retain the source sheet for unfolding. Check tool clearances, strain and springback separately."
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 1600.0 | 16.0 |

## Verification

- [`tests/ops/sheet/test_forming.py::test_press`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_forming.py)
- [`tests/ops/sheet/test_forming.py::test_invalid_press`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_forming.py)

[Related operations](../capabilities.md#sheet) · [Agent guide](../agent-guide.md) · `cadforai describe sheet.form_tool --format json`
