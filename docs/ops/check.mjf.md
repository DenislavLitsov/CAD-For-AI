# check.mjf

Multi Jet Fusion print check: trapped powder, the thinnest wall and escape holes.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part as printed. |
| `printer` | `ProfileRef` | required | powder-bed fusion printer profile (min_wall_mm, min_escape_hole_mm). |
| `required_openings` | `int \| None` | `null` | minimum usable outlets in each chamber. Omit for a warning below two. |
| `opening_loss_mm` | `float mm >=0` | `0` | diameter loss added to the opening limit. |
| `max_section_mm` | `float mm >0 \| None` | `null` | largest allowed inscribed sphere diameter. |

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
| `min_clearance_mm` | mm | scalar | gap between separate bodies, null for a single component |
| `thick_section_max_mm` | mm | scalar | largest sampled section diameter |
| `section_basis` | enum | scalar | basis of the largest section estimate |
| `thick_section_at_mm` | mm | vec3 | largest sampled sphere centre |
| `section_margin_mm` | mm | scalar | requested maximum minus sampled maximum |
| `trapped_powder_volume_mm3` | mm3 | scalar | powder sealed in voids without an escape hole |
| `min_wall_mm` | mm | scalar | thinnest wall |
| `escape_holes` | count | scalar | holes into cavities of at least the printer's minimum |

## Interpretation

Uses powder connectivity, clearance and local thickness checks per printer. SLS profiles are accepted as proxies with W_ESTIMATE.
Use printer:mjf_generic_pa12 as a starting point and verify the actual process limits.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PROFILE_INVALID`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`, `E_TOO_LARGE`, `W_LOW_RESOLUTION`, `W_ESTIMATE`, `MJF_TRAPPED`, `MJF_ESCAPE_SMALL`, `MJF_ESCAPE_COUNT`, `MJF_THIN_WALL`, `MJF_CLEARANCE`, `MJF_BED_FIT`, `MJF_THICK_SECTION`.

## Example 1

hollow sphere 10/8 without escape holes traps its cavity, 4/3 pi 8^3 = 2144.661 mm3

Pass this object to the MCP tool `cad_call`. For `cadforai check.mjf --json -` send just `params` on stdin.

```json
{
  "op": "check.mjf",
  "params": {
    "model": "fixture:hollow_sphere",
    "printer": "printer:sls_generic_pa12"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.145,
    "fits_bed_rotated_deg": 1,
    "min_clearance_mm": 1e-06,
    "min_wall_mm": 0.001,
    "trapped_powder_volume_mm3": 174,
    "voxel_mm": 0.289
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
        "mjf.trapped_powder_volume_mm3",
        "fail",
        2140,
        0,
        -2140
      ],
      [
        "mjf.min_wall_mm",
        "pass",
        1.996,
        0.8,
        1.196
      ],
      [
        "mjf.escape_holes",
        "warn",
        0,
        2,
        -2
      ],
      [
        "mjf.fits_bed",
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
    "cavities": 1,
    "cavities_below_target": 1,
    "escape_holes": 0,
    "fits_bed": true,
    "fits_bed_rotated_deg": 0,
    "hole_limit_mm": 5,
    "min_clearance_mm": null,
    "min_holes_per_cavity": 0,
    "min_wall_mm": 1.996,
    "opening_loss_mm": 0,
    "opening_target": 2,
    "printer": "printer:sls_generic_pa12",
    "section_basis": "inscribed_sphere",
    "size_mm": [
      20,
      20,
      20
    ],
    "thick_section_at_mm": [
      1.4,
      7.46,
      5.05
    ],
    "thick_section_max_mm": 2.08,
    "trapped_powder_volume_mm3": 2140
  },
  "findings": {
    "n": 1,
    "top": [
      {
        "at": [
          0,
          0,
          10
        ],
        "code": "MJF_TRAPPED",
        "extent": [
          0,
          0,
          10,
          0,
          0,
          10
        ],
        "hint": "Trapped powder. Review opening size, exit path and count in each chamber.",
        "ref": "hollow_sphere.inner",
        "sev": "fail",
        "size": 2138.14,
        "z_mm": [
          9.999,
          9.999
        ]
      }
    ]
  },
  "method": "voxel",
  "more": [
    "data.cavity_details"
  ],
  "ok": true,
  "op": "check.mjf@1.0.0",
  "summary": "FAIL trapped 2138 mm3; escape holes 0, min 0 per cavity; wall 2 mm; thickest 2.08 mm (estimate)",
  "verdict": "fail",
  "warn": [
    {
      "code": "W_ESTIMATE",
      "msg": "SLS profile used as a proxy for MJF. Replace it with qualified process limits."
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `trapped_powder_volume_mm3` | 2144.661 | 42.89322 |
| `escape_holes` | 0 | 0.0 |

## Example 2

A 10 mm cube exceeds the requested 8 mm section limit. Review the failing section check.

Pass this object to the MCP tool `cad_call`. For `cadforai check.mjf --json -` send just `params` on stdin.

```json
{
  "op": "check.mjf",
  "params": {
    "max_section_mm": 8,
    "model": "fixture:cube",
    "printer": "printer:mjf_generic_pa12"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `thick_section_max_mm` | 10 | 0.3 |
| `section_margin_mm` | -2 | 0.3 |

## Verification

- [`tests/ops/check/test_processes.py::test_mjf`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)
- [`tests/ops/check/test_processes.py::test_invalid_process`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.mjf --format json`
