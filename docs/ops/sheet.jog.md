# sheet.jog

Offset a strip of a sheet by two opposite bends (a Z step) along a line.

**Stable** · version 1.0.0

Requires `brep`.

Accepted model kinds include brep.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | a sheet-metal part. |
| `edge` | `EdgeSel` | required | the edge or line the jog runs along. |
| `offset_mm` | `float mm` | required | height of the step (outside). |
| `angle_deg` | `float deg` | `90` | angle of the two bends. |
| `bend_radius_mm` | `float mm >0 \| None` | `null` | inside bend radius (default: the sheet's). |
| `position_ratio` | `float ratio` | `0.5` | share of the remaining straight length that stays on the stationary side. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `run_mm` | mm | scalar | straight inclined web |
| `rise_mm` | mm | scalar | signed step between like faces |
| `flat_area_mm2` | mm2 | scalar | unfolded area |
| `volume_mm3` | mm3 | scalar | volume of formed sheet |
| `bends` | count | scalar | bends added |
| `flat_length_mm` | mm | scalar | developed length across the jog |

## Interpretation

Choose a straight outside edge on one flat face. The step moves that side toward the face normal for positive offset_mm.
The magnitude is the outside height including one thickness. The operation checks developed area and both bend directions.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`, `W_ESTIMATE`.

## Example 1

a jog bends material that is already there, so the developed length of the blank is kept by definition (70 - 2 BD, BD = 2 (r + t) - pi/2 (r + K t) = 1.6438, the flat of a 30/10/30 Z); the case pins the two bends and that invariant, not where the jog lies

Pass this object to the MCP tool `cad_call`. For `cadforai sheet.jog --json -` send just `params` on stdin.

```json
{
  "op": "sheet.jog",
  "params": {
    "edge": "base.edge[e]",
    "model": "fixture:part_sheet_flat:w_mm=66.71238898,h_mm=10,t_mm=1,r_mm=1",
    "offset_mm": 10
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
    "bends": 2,
    "flat_area_mm2": 667.124,
    "flat_length_mm": 66.712,
    "rise_mm": 9,
    "run_mm": 6,
    "volume_mm3": 667.12
  },
  "method": "exact_brep",
  "models": {
    "out": "part_sheet_flat@v1"
  },
  "ok": true,
  "op": "sheet.jog@1.0.0",
  "summary": "bends 2, flat_length_mm 66.712, run_mm 6"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `bends` | 2.0 | 0.0 |
| `flat_length_mm` | 66.71238898038469 | 6.671238898038468e-05 |

## Verification

- [`tests/ops/sheet/test_forming.py::test_jog`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_forming.py)
- [`tests/ops/sheet/test_forming.py::test_invalid_jog`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_forming.py)

[Related operations](../capabilities.md#sheet) · [Agent guide](../agent-guide.md) · `cadforai describe sheet.jog --format json`
