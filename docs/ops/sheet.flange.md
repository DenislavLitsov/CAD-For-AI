# sheet.flange

Bend a wall off free straight edges of a sheet-metal part.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | a sheet part. |
| `edge` | `EdgeSel` | required | free straight edges (fl.edge[tip]). |
| `length_mm` | `float mm >0` | required | outside length from the outer virtual sharp. |
| `angle_deg` | `float deg` | `90` | positive folds toward the face normal. |
| `bend_radius_mm` | `float mm >0 \| None` | `null` | inside radius (default: the sheet's). |
| `position` | `bend_outside\|material_inside\|material_outside\|center` | `"bend_outside"` | bend_outside starts at the edge; material_*: that mould line on it. |
| `relief` | `rect\|round\|none` | `"rect"` | where a bend ends inside the sheet. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `bends` | count | scalar | bends added |
| `volume_mm3` | mm3 | scalar | metal volume after the flange |

## Interpretation

Roles bend[<edge>] flange[<edge>]; free edges <feature>.edge[tip|end_a|end_b]. L with outside legs a, b:
base face a, length_mm b, material_outside.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai sheet.flange --json -` send just `params` on stdin.

```json
{
  "op": "sheet.flange",
  "params": {
    "angle_deg": 90,
    "edge": "fl.edge[tip]",
    "length_mm": 10,
    "model": "fixture:part_sheet_l",
    "position": "material_outside"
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
    "bends": 1,
    "volume_mm3": 1068.5
  },
  "method": "exact_brep",
  "models": {
    "out": "part_sheet_l@v1"
  },
  "ok": true,
  "op": "sheet.flange@1.0.0",
  "summary": "bends 1, volume_mm3 1068.5"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `bends` | 1.0 | 0.0 |

## Verification

- [`tests/ops/sheet/test_flange.py::test_l_bracket_outside_legs_and_metal_volume`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_flange.py)
- [`tests/ops/sheet/test_flange.py::test_flange_names_and_new_free_edges`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_flange.py)
- [`tests/ops/sheet/test_flange.py::test_positions_shift_the_bend`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_flange.py)
- [`tests/ops/sheet/test_flange.py::test_plain_solid_and_inner_edge_are_rejected`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_flange.py)
- [`tests/ops/sheet/test_flange.py::test_too_short_a_flange_gets_a_retry`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_flange.py)

[Related operations](../capabilities.md#sheet) · [Agent guide](../agent-guide.md) · `cadforai describe sheet.flange --format json`
