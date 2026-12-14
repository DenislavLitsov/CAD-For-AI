# sheet.unfold

Develop a sheet part into its flat blank: CUT outline, bend lines and the bend table.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | a sheet-metal part (a plain solid: run sheet.from_solid first). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `flat_size_mm` | mm | vec2 | blank size [x, y] as laid out |
| `area_mm2` | mm2 | scalar | blank area |
| `bends` | table | table | ref angle_deg radius_mm allowance_mm deduction_mm up |

## Interpretation

models.out is a flat (CUT outline; BEND_UP / BEND_DOWN centre lines; lower-left corner at the origin).
Bends develop at r + K t: BA = angle x (r + K t), BD = 2 (r + t) tan(angle / 2) - BA (null from 180 deg:
hems, curls). A K-factor or radius that was defaulted warns W_ESTIMATE.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_GEOM_OP_FAILED`, `W_ESTIMATE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai sheet.unfold --json -` send just `params` on stdin.

```json
{
  "op": "sheet.unfold",
  "params": {
    "model": "fixture:part_sheet_l"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06,
    "rel": 1e-06
  },
  "data": {
    "area_mm2": 467.124,
    "bends": {
      "cols": [
        "ref",
        "angle_deg",
        "radius_mm",
        "allowance_mm",
        "deduction_mm",
        "up"
      ],
      "rows": [
        [
          "fl.bend[base.edge[e]]",
          90,
          2,
          4.712,
          3.288,
          true
        ]
      ]
    },
    "flat_size_mm": [
      10,
      46.712
    ]
  },
  "method": "exact_brep",
  "models": {
    "out": "part_sheet_l-unfold@v1"
  },
  "ok": true,
  "op": "sheet.unfold@1.0.0",
  "summary": "flat_size_mm (10, 46.712), area_mm2 467.124"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 467.12389 | 0.001 |

## Verification

- [`tests/ops/sheet/test_unfold.py::test_l_bracket_t2_r2_k05_20_30`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_unfold.py)
- [`tests/ops/sheet/test_unfold.py::test_l_bracket_t1_r1_k044_20_20`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_unfold.py)
- [`tests/ops/sheet/test_unfold.py::test_flat_layers_and_bend_table`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_unfold.py)
- [`tests/ops/sheet/test_unfold.py::test_plain_solid_needs_from_solid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_unfold.py)
- [`tests/ops/sheet/test_unfold.py::test_hems_have_no_deduction`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_unfold.py)
- [`tests/ops/sheet/test_unfold.py::test_assumed_k_factor_is_an_estimate`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_unfold.py)

[Related operations](../capabilities.md#sheet) · [Agent guide](../agent-guide.md) · `cadforai describe sheet.unfold --format json`
