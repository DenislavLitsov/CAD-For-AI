# check.dmls

Metal powder-bed (DMLS/SLM) check: overhang, unsupported down-skin, walls, trapped powder.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part as printed. |
| `printer` | `ProfileRef` | required | metal powder-bed printer profile (layer, overhang limit, minimum wall, min_escape_hole_mm). |
| `supports` | `MeshIn \| None` | `null` | separate support geometry placed in the same frame. |
| `support_gap_mm` | `float mm >=0` | `0.1` | maximum acceptable vertical distance to support. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `printer` | ref | scalar | effective printer profile |
| `bed_mm` | mm | vec3 | available X, Y and Z build dimensions |
| `size_mm` | mm | vec3 | current model extents in X, Y and Z |
| `fits_bed` | bool | scalar | fits after translation in this orientation |
| `fits_bed_rotated_deg` | deg | scalar | suggested Z rotation in one-degree steps, null if no fit found |
| `bed_excess_mm` | mm | scalar | largest dimension overshoot in the current orientation |
| `downskin_mm2` | mm2 | scalar | area beyond angular limit before checking supports |
| `layers` | count | scalar | layers sampled |
| `overhang_deg` | deg | scalar | profile overhang limit from vertical |
| `layer_mm` | mm | scalar | profile layer height |
| `overhang_layers` | table | table | one-based layer, height and projected overhang area |
| `overhang_mm2` | mm2 | scalar | projected area steeper than the printer's overhang limit |
| `unsupported_downskin_mm2` | mm2 | scalar | down-facing area without support |
| `thin_wall_min_mm` | mm | scalar | thinnest wall |
| `cavities` | count | scalar | sealed voids and narrow regions included in the opening check |
| `min_holes_per_cavity` | count | scalar | fewest usable openings in one such region, null without cavities |
| `hole_limit_mm` | mm | scalar | profile opening diameter plus expected diameter loss |
| `opening_target` | count | scalar | usable openings sought in every cavity |
| `cavities_below_target` | count | scalar | chambers with fewer usable openings than the target |
| `opening_loss_mm` | mm | scalar | diameter loss applied to the required opening width |
| `cavity_details` | table | table | centres, volumes, trapped state, exit width, usable count and opening widths |
| `trapped_powder_volume_mm3` | mm3 | scalar | powder in voids without a large enough escape hole |
| `escape_holes` | count | scalar | holes of at least min_escape_hole_mm into cavities (sealed or narrow) |

## Interpretation

Layer offsets estimate projected overhang. Downskin area uses downward facets beyond the profile limit.
An optional support mesh is sampled directly below these facets. The check excludes thermal and stress effects.
A void without an escape hole of the profile's size fails. One usable hole per void is a warning.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PROFILE_INVALID`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`, `E_TOO_LARGE`, `W_LOW_RESOLUTION`, `W_ESTIMATE`, `DMLS_WALL`, `DMLS_DOWN_SKIN`, `DMLS_BED_FIT`, `DMLS_TRAPPED`, `DMLS_ESCAPE_SMALL`, `DMLS_ESCAPE_COUNT`.

## Example 1

a 45 deg chamfer under a 45 deg rule: exact layer offsets, as check.fdm, give overhang 0

Pass this object to the MCP tool `cad_call`. For `cadforai check.dmls --json -` send just `params` on stdin.

```json
{
  "op": "check.dmls",
  "params": {
    "model": "fixture:chamfer_block:angle_deg=45,segments=24",
    "printer": "printer:dmls_generic"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "overhang_mm2": 0,
    "thin_wall_min_mm": 0.001,
    "trapped_powder_volume_mm3": 0.00238,
    "voxel_mm": 0.13333333333333333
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
        "dmls.thin_wall_min_mm",
        "pass",
        15,
        0.8,
        14.2
      ],
      [
        "dmls.fits_bed",
        "pass",
        true,
        true,
        null
      ],
      [
        "dmls.unsupported_downskin_mm2",
        "pass",
        0,
        0,
        0
      ],
      [
        "dmls.trapped_powder_volume_mm3",
        "pass",
        0,
        0,
        0
      ]
    ]
  },
  "data": {
    "bed_excess_mm": 0,
    "bed_mm": [
      250,
      250,
      325
    ],
    "cavities": 0,
    "cavities_below_target": 0,
    "downskin_mm2": 0,
    "escape_holes": 0,
    "fits_bed": true,
    "fits_bed_rotated_deg": 0,
    "hole_limit_mm": 5,
    "layer_mm": 0.04,
    "layers": 375,
    "min_holes_per_cavity": null,
    "opening_loss_mm": 0,
    "opening_target": 2,
    "overhang_deg": 45,
    "overhang_layers": {
      "cols": [
        "layer",
        "z_mm",
        "area_mm2"
      ],
      "rows": []
    },
    "overhang_mm2": 0,
    "printer": "printer:dmls_generic",
    "size_mm": [
      20,
      20,
      15
    ],
    "thin_wall_min_mm": 15,
    "trapped_powder_volume_mm3": 0,
    "unsupported_downskin_mm2": 0
  },
  "method": "sampled",
  "more": [
    "data.cavity_details"
  ],
  "ok": true,
  "op": "check.dmls@1.0.0",
  "summary": "PASS dmls.thin_wall_min_mm 15 mm, dmls.fits_bed True, dmls.unsupported_downskin_mm2 0 mm2",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `overhang_mm2` | 0.0 | 0.0 |

## Verification

- [`tests/ops/check/test_processes.py::test_dmls`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)
- [`tests/ops/check/test_processes.py::test_dmls_finds_powder_that_cannot_leave`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)
- [`tests/ops/check/test_processes.py::test_dmls_takes_the_escape_hole_of_the_metal_profile`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)
- [`tests/ops/check/test_processes.py::test_invalid_process`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.dmls --format json`
