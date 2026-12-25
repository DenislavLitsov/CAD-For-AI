# check.fdm

Will it print on FDM? Overhangs, islands, thin walls, necks, gaps, bed fit.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part (a B-rep keeps its names). |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | FDM printer profile. |
| `layer_plan` | `str` | `"profile"` | "profile" or "gcode:<toolpath ref>". |
| `overhang_deg` | `float deg >=0 <=90` | `45` | overhang limit from vertical. |
| `z_gap_layers` | `int >=0` | `2` | fewest empty layers between bodies. |
| `between` | `list[EntitySel] \| None` | `null` | gap-check targets (default every body pair). |
| `bridge_max_mm` | `float mm >0 \| None` | `null` | longest bridge (default printer's). |
| `island_share_ratio` | `float ratio >=0 <=1` | `0.03` | least supported share of a region. |
| `place` | `bool` | `true` | drop it onto the bed (z = 0) first. |
| `overhang_file` | `bool` | `false` | save projected overhang triangles by layer in files.overhang (CSV). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `layers` | count | scalar | layers of the layer plan |
| `bodies` | count | scalar | separate bodies |
| `bodies_off_bed` | count | scalar | bodies whose lowest point is above the bed |
| `fits_bed` | bool | scalar | fits the build volume as placed |
| `fits_bed_rotated_deg` | deg | scalar | z rotation with the most clearance when it does not fit as placed |
| `islands` | count | scalar | places where a layer starts in mid-air |
| `overhang_mm2` | mm2 | scalar | projected xy area steeper than overhang_deg |
| `thin_under_1line_mm2` | mm2 | scalar | xy area of regions narrower than one line |
| `thin_under_2lines_mm2` | mm2 | scalar | xy area of regions narrower than two lines |
| `sparse_core_area_mm2` | mm2 | scalar | largest sparse core of a flagged neck (0: none) |
| `predicted_fill_min_ratio` | ratio | scalar | lowest predicted fill of a neck (null: no neck) |
| `bridge_max_span_mm` | mm | scalar | longest bridge (null: none) |
| `z_gap_min_layers` | count | scalar | fewest empty layers between counted bodies (null: none) |
| `xy_gap_min_mm` | mm | scalar | smallest in-layer distance between bodies within 2 mm (null: none) |
| `first_layer_contact_mm2` | mm2 | scalar | area touching the bed |
| `first_layer_gap_min_mm` | mm | scalar | smallest gap between first-layer pieces (null: one piece) |

[Diagnostics](../errors.md) include `FDM_ISLAND`, `FDM_OVERHANG`, `FDM_THIN_1LINE`, `FDM_THIN_2LINES`, `FDM_SPARSE_CORE`, `FDM_BRIDGE`, `FDM_Z_GAP`, `FDM_GAP_FUSE`, `FDM_OFF_BED`, `FDM_BED_FIT`, `FDM_FIRST_LAYER_GAP`, `FDM_BELOW_BED`, `FDM_NO_LAYER`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai check.fdm --json -` send just `params` on stdin.

```json
{
  "op": "check.fdm",
  "params": {
    "model": "fixture:t_bar"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_deg": 0.3,
    "abs_mm": 0.001,
    "abs_mm2": 0.01,
    "abs_ratio": 0.005,
    "bridge_max_span_mm": 0.05,
    "fits_bed_rotated_deg": 1,
    "overhang_mm2": 0.01
  },
  "checks": {
    "cols": [
      "id",
      "status",
      "value",
      "limit",
      "margin"
    ],
    "rows": [
      [
        "fdm.islands",
        "fail",
        1,
        0,
        -1
      ],
      [
        "fdm.bodies_off_bed",
        "pass",
        0,
        0,
        0
      ],
      [
        "fdm.fits_bed",
        "pass",
        true,
        true,
        null
      ],
      [
        "fdm.thin_under_1line_mm2",
        "pass",
        0,
        0,
        0
      ],
      [
        "fdm.overhang_mm2",
        "warn",
        390,
        0,
        -390
      ],
      [
        "fdm.thin_under_2lines_mm2",
        "pass",
        0,
        0,
        0
      ],
      [
        "fdm.predicted_fill_min_ratio",
        "pass",
        1,
        0.9,
        0.1
      ]
    ]
  },
  "data": {
    "bodies": 1,
    "bodies_off_bed": 0,
    "bridge_max_span_mm": null,
    "first_layer_contact_mm2": 10,
    "first_layer_gap_min_mm": null,
    "fits_bed": true,
    "fits_bed_rotated_deg": 0,
    "islands": 1,
    "layers": 60,
    "overhang_mm2": 390,
    "predicted_fill_min_ratio": 1,
    "sparse_core_area_mm2": 0,
    "thin_under_1line_mm2": 0,
    "thin_under_2lines_mm2": 0,
    "xy_gap_min_mm": null,
    "z_gap_min_layers": null
  },
  "findings": {
    "n": 3,
    "top": [
      {
        "at": [
          -10.25,
          0,
          10.1
        ],
        "code": "FDM_ISLAND",
        "extent": [
          -10.25,
          0,
          10.1,
          -10.25,
          0,
          10.1
        ],
        "hint": "starts in mid-air: add support or a 45 deg chamfer",
        "ref": "bar.bottom",
        "sev": "fail",
        "size": 400,
        "z_mm": [
          10.1,
          10.1
        ]
      },
      {
        "at": [
          -10.25,
          0,
          10.1
        ],
        "code": "FDM_OVERHANG",
        "extent": [
          -10.25,
          0,
          10.1,
          -10.25,
          0,
          10.1
        ],
        "hint": "steeper than 45 deg: chamfer it or add support",
        "ref": "bar.bottom",
        "sev": "warn",
        "size": 195,
        "z_mm": [
          10.1,
          10.1
        ]
      },
      {
        "at": [
          10.25,
          0,
          10.1
        ],
        "code": "FDM_OVERHANG",
        "extent": [
          10.25,
          0,
          10.1,
          10.25,
          0,
          10.1
        ],
        "hint": "steeper than 45 deg: chamfer it or add support",
        "ref": "bar.bottom",
        "sev": "warn",
        "size": 195,
        "z_mm": [
          10.1,
          10.1
        ]
      }
    ]
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "check.fdm@1.0.0",
  "summary": "FAIL islands 1; overhang 390 mm2; thin 0/0 mm2 (1/2 lines); neck fill 1",
  "verdict": "fail"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `islands` | 1 | 0 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai check.fdm --json -` send just `params` on stdin.

```json
{
  "op": "check.fdm",
  "params": {
    "model": "fixture:chamfer_block:angle_deg=45,segments=24"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `overhang_mm2` | 0.0 | 0.01 |

## Example 3

Pass this object to the MCP tool `cad_call`. For `cadforai check.fdm --json -` send just `params` on stdin.

```json
{
  "op": "check.fdm",
  "params": {
    "model": "fixture:neck"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `predicted_fill_min_ratio` | 0.597 | 0.01 |

## Verification

- [`tests/ops/check/test_fdm.py::test_roof_bridge_span`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_fdm.py)
- [`tests/ops/check/test_fdm.py::test_bar_bed_fit_rotation`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_fdm.py)
- [`tests/ops/check/test_fdm.py::test_thin_walls_by_line_count`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_fdm.py)
- [`tests/ops/check/test_fdm.py::test_inverted_frustum_overhang`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_fdm.py)
- [`tests/ops/check/test_fdm.py::test_sphere_overhang_is_the_projected_cap`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_fdm.py)
- [`tests/ops/check/test_fdm.py::test_chamfer_45_raises_no_overhang`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_fdm.py)
- [`tests/ops/check/test_fdm.py::test_t_bar_has_one_island_at_the_bar_underside`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_fdm.py)
- [`tests/ops/check/test_fdm.py::test_neck_sparse_core_predicted_fill`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_fdm.py)
- [`tests/ops/check/test_fdm.py::test_z_gap_counts_empty_mid_planes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_fdm.py)
- [`tests/ops/check/test_fdm.py::test_xy_gap_against_pip_radial`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_fdm.py)
- [`tests/ops/check/test_fdm.py::test_what_ends_below_the_middle_of_a_layer_is_not_judged`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_fdm.py)
- [`tests/ops/check/test_lengths_at_the_limit.py::test_a_gap_of_exactly_the_least_is_wide_enough`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_lengths_at_the_limit.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.fdm --format json`
