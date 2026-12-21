# sheet.miter

Cut the corner of a flange at an angle so neighbouring flanges meet.

**Stable** · version 1.0.0

Requires `brep`.

Accepted model kinds include brep.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | a sheet-metal part. |
| `vertices` | `str` | required | the corner vertices (or the flange edge ending there) to miter. |
| `angle_deg` | `float deg` | required | miter angle from the flange's end. |
| `end` | `first\|last\|both` | `"first"` | corner to select for a free rim edge. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `removed_mm2` | mm2 | scalar | signed removed area |
| `corners` | count | scalar | number of corners |
| `volume_mm3` | mm3 | scalar | volume after miter |
| `flange_area_mm2` | mm2 | scalar | area of the mitered flange |

## Interpretation

Choose flange rim endpoints on a single wall. Positive angles trim, negative angles extend.
An edge selects its first corner in increasing XYZ coordinate order by default. The bend remains square.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`, `W_ESTIMATE`.

## Example 1

the 20 x 30 wall (24 outside - r 2 - t 2) mitered 45 deg at one end loses 20 x 20 / 2 = 200

Pass this object to the MCP tool `cad_call`. For `cadforai sheet.miter --json -` send just `params` on stdin.

```json
{
  "op": "sheet.miter",
  "params": {
    "angle_deg": 45,
    "model": "fixture:part_sheet_l:a_mm=30,b_mm=24,w_mm=30",
    "vertices": "fl.edge[tip]"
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
    "corners": 1,
    "flange_area_mm2": 400,
    "removed_mm2": 200,
    "volume_mm3": 2642.74
  },
  "method": "exact_brep",
  "models": {
    "out": "part_sheet_l@v1"
  },
  "ok": true,
  "op": "sheet.miter@1.0.0",
  "summary": "flange_area_mm2 400, corners 1, removed_mm2 200"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `flange_area_mm2` | 400.0 | 0.00039999999999999996 |

## Verification

- [`tests/ops/sheet/test_forming.py::test_miter`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_forming.py)
- [`tests/ops/sheet/test_forming.py::test_invalid_miter`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_forming.py)

[Related operations](../capabilities.md#sheet) · [Agent guide](../agent-guide.md) · `cadforai describe sheet.miter --format json`
