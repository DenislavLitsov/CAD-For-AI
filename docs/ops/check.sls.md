# check.sls

Powder-bed print check: trapped powder, escape holes, walls, clearance, thick sections.

**Stable** · version 1.3.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part or parts as printed (a B-rep is tessellated at tess_tol_mm). |
| `printer` | `ProfileRef` | `"printer:sls_generic_pa12"` | powder-bed profile with bed_mm, min_wall_mm, min_escape_hole_mm and min_clearance_mm. |
| `required_openings` | `int >=1 \| None` | `null` | minimum usable exits per cavity. A supplied count is mandatory. Default warns below two. |
| `opening_loss_mm` | `float mm >=0` | `0` | expected reduction in escape diameter, added to the printer requirement. |
| `max_section_mm` | `float mm >0 \| None` | `null` | optionally limit the largest inscribed sphere diameter. Requires sphere samples. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `printer` | ref | scalar | effective printer profile |
| `bed_mm` | mm | vec3 | available X, Y and Z build dimensions |
| `size_mm` | mm | vec3 | current model extents in X, Y and Z |
| `fits_bed` | bool | scalar | fits after translation in this orientation |
| `fits_bed_rotated_deg` | deg | scalar | suggested Z rotation in one-degree steps, null if no fit found |
| `bed_excess_mm` | mm | scalar | largest dimension overshoot in the current orientation |
| `cavities` | count | scalar | sealed voids and narrow regions included in the opening check |
| `min_holes_per_cavity` | count | scalar | fewest usable openings in one such region, null without cavities |
| `hole_limit_mm` | mm | scalar | profile opening diameter plus expected diameter loss |
| `opening_target` | count | scalar | usable openings sought in every cavity |
| `cavities_below_target` | count | scalar | chambers with fewer usable openings than the target |
| `opening_loss_mm` | mm | scalar | diameter loss applied to the required opening width |
| `cavity_details` | table | table | centres, volumes, trapped state, exit width, usable count and opening widths |
| `trapped_powder_volume_mm3` | mm3 | scalar | powder in voids without a large enough escape hole |
| `escape_holes` | count | scalar | holes of at least min_escape_hole_mm into cavities (sealed or narrow) |
| `min_wall_mm` | mm | scalar | thinnest wall (exact rays across the walls) |
| `min_clearance_mm` | mm | scalar | smallest gap between separate bodies, null for a single body |
| `thick_section_max_mm` | mm | scalar | largest inscribed sphere diameter |
| `section_basis` | enum | scalar | inscribed_sphere, ray_percentile or missing |
| `thick_section_at_mm` | mm | vec3 | centre of a largest sampled sphere in model coordinates |
| `section_margin_mm` | mm | scalar | requested section maximum minus sampled sphere diameter |

## Interpretation

A region without a wide enough path traps powder. Check cavity_details per region.
Hole width uncertainty is about one voxel. Walls use rays and inscribed spheres.
Warping and cleaning effort are not estimated.

[Diagnostics](../errors.md) include `W_CHECK_DEFAULT_PRINTER`, `E_PROFILE_INVALID`, `E_PARAM_RANGE`, `SLS_BED_FIT`, `SLS_TRAPPED`, `SLS_ESCAPE_SMALL`, `SLS_ESCAPE_COUNT`, `SLS_THIN_WALL`, `SLS_CLEARANCE`, `SLS_THICK_SECTION`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai check.sls --json -` send just `params` on stdin.

```json
{
  "op": "check.sls",
  "params": {
    "model": "fixture:two_boxes:gap_mm=0.3"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.104,
    "fits_bed_rotated_deg": 1,
    "min_clearance_mm": 1e-06,
    "min_wall_mm": 0.001,
    "trapped_powder_volume_mm3": 0.00877,
    "voxel_mm": 0.207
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
        "sls.trapped_powder_volume_mm3",
        "pass",
        0,
        0,
        0
      ],
      [
        "sls.min_clearance_mm",
        "fail",
        0.3,
        0.5,
        -0.2
      ],
      [
        "sls.min_wall_mm",
        "pass",
        10,
        0.8,
        9.2
      ],
      [
        "sls.fits_bed",
        "pass",
        true,
        true,
        null
      ]
    ]
  },
  "data": {
    "bed_excess_mm": 0,
    "bed_mm": [
      200,
      250,
      330
    ],
    "cavities": 0,
    "cavities_below_target": 0,
    "escape_holes": 0,
    "fits_bed": true,
    "fits_bed_rotated_deg": 0,
    "hole_limit_mm": 5,
    "min_clearance_mm": 0.3,
    "min_holes_per_cavity": null,
    "min_wall_mm": 10,
    "opening_loss_mm": 0,
    "opening_target": 2,
    "printer": "printer:sls_generic_pa12",
    "section_basis": "inscribed_sphere",
    "size_mm": [
      20.3,
      10,
      10
    ],
    "thick_section_at_mm": [
      -5.1,
      0.05,
      5.05
    ],
    "thick_section_max_mm": 10,
    "trapped_powder_volume_mm3": 0
  },
  "findings": {
    "n": 1,
    "top": [
      {
        "at": [
          0,
          0,
          5
        ],
        "code": "SLS_CLEARANCE",
        "extent": [
          0,
          0,
          5,
          0,
          0,
          5
        ],
        "hint": "parts closer than 0.5 mm sinter together: widen the gap",
        "limit": 0.5,
        "ref": "box_a.side[+x]",
        "sev": "fail",
        "size": 0.2,
        "unit": "mm",
        "value": 0.3
      }
    ]
  },
  "method": "voxel",
  "more": [
    "data.cavity_details"
  ],
  "ok": true,
  "op": "check.sls@1.3.0",
  "summary": "FAIL trapped 0 mm3; wall 10 mm; clearance 0.3 mm; thickest 10 mm",
  "verdict": "fail",
  "warn": [
    {
      "code": "W_CHECK_DEFAULT_PRINTER",
      "msg": "the default printer printer:fdm_generic_0.4 is a fdm printer; check.sls used printer:sls_generic_pa12"
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `min_clearance_mm` | 0.3 | 1e-06 |

## Example 2

A 10 mm cube exceeds the requested 8 mm section limit.

Pass this object to the MCP tool `cad_call`. For `cadforai check.sls --json -` send just `params` on stdin.

```json
{
  "op": "check.sls",
  "params": {
    "max_section_mm": 8,
    "model": "fixture:cube"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `thick_section_max_mm` | 10 | 0.3 |
| `section_margin_mm` | -2 | 0.3 |

## Verification

- [`tests/ops/check/test_process_envelopes.py::test_print_size_and_rotation`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_process_envelopes.py)
- [`tests/ops/check/test_sls.py::test_hollow_sphere_traps_powder`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sls.py)
- [`tests/ops/check/test_sls.py::test_escape_holes_release_it`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sls.py)
- [`tests/ops/check/test_cavity_outlets.py::test_holes_are_checked_on_each_chamber`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_cavity_outlets.py)
- [`tests/ops/check/test_sls.py::test_parts_too_close_fail_the_clearance`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sls.py)
- [`tests/ops/check/test_sls.py::test_walls_and_thick_sections`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sls.py)
- [`tests/ops/check/test_sls.py::test_section_limit_and_location`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sls.py)
- [`tests/ops/check/test_cavity_outlets.py::test_explicit_outlet_requirement_and_diameter_loss`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_cavity_outlets.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.sls --format json`
