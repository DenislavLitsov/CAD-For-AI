# check.sla

Resin print check: islands, suction cups, trapped resin, drain holes, walls, peel area.

**Stable** · version 1.3.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part as printed (a B-rep is tessellated at tess_tol_mm). |
| `printer` | `ProfileRef` | `"printer:sla_generic_msla"` | resin profile with bed_mm, layer_mm, min_wall_mm and min_drain_hole_mm. |
| `required_openings` | `int >=1 \| None` | `null` | minimum usable drains per cavity. A supplied count is mandatory. Default warns below two. |
| `opening_loss_mm` | `float mm >=0` | `0` | expected reduction in drain diameter, added to the printer requirement. |
| `max_peel_area_mm2` | `float mm2 >0 \| None` | `null` | optionally fail above this sampled cross-section area, independent of peel force. |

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
| `islands` | count | scalar | places where a layer starts in mid-air (needs a support) |
| `cups` | count | scalar | cavities open downward (suction, trapped resin) |
| `trapped_volume_mm3` | mm3 | scalar | resin in voids without a large enough drain |
| `drain_holes` | count | scalar | holes of at least min_drain_hole_mm into cavities (sealed or narrow) |
| `min_wall_mm` | mm | scalar | thinnest wall (exact rays across the walls) |
| `peel_area_max_mm2` | mm2 | scalar | largest sampled layer area |
| `peel_layer` | count | scalar | first one-based layer at the maximum area |
| `peel_z_mm` | mm | scalar | sample plane of the maximum area in model coordinates |
| `layers` | count | scalar | sampled layers |
| `peel_margin_mm2` | mm2 | scalar | requested area limit less the maximum sampled area |
| `cup_volume_mm3` | mm3 | scalar | estimated total volume of downward cups, separate from sealed cavities |

## Interpretation

Layer sections identify islands. Voxel hole width uncertainty is about one voxel.
Check the minimum per cavity and cavity_details. Wall rays are sampled.
Supports and peel forces are not simulated.

[Diagnostics](../errors.md) include `W_CHECK_DEFAULT_PRINTER`, `E_PROFILE_INVALID`, `E_PARAM_RANGE`, `SLA_BED_FIT`, `SLA_ISLAND`, `SLA_CUP`, `SLA_TRAPPED`, `SLA_DRAIN_SMALL`, `SLA_DRAIN_COUNT`, `SLA_THIN_WALL`, `SLA_PEEL_AREA`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai check.sla --json -` send just `params` on stdin.

```json
{
  "op": "check.sla",
  "params": {
    "model": "fixture:hollow_sphere"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.125,
    "abs_mm2": 0.01,
    "fits_bed_rotated_deg": 1,
    "min_wall_mm": 0.001,
    "trapped_volume_mm3": 151,
    "voxel_mm": 0.25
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
        "sla.islands",
        "pass",
        0,
        0,
        0
      ],
      [
        "sla.trapped_volume_mm3",
        "fail",
        2140,
        0,
        -2140
      ],
      [
        "sla.cups",
        "pass",
        0,
        0,
        0
      ],
      [
        "sla.drain_holes",
        "warn",
        0,
        2,
        -2
      ],
      [
        "sla.min_wall_mm",
        "pass",
        1.996,
        0.5,
        1.496
      ],
      [
        "sla.fits_bed",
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
      130,
      80,
      160
    ],
    "cavities": 1,
    "cavities_below_target": 1,
    "cup_volume_mm3": 0,
    "cups": 0,
    "drain_holes": 0,
    "fits_bed": true,
    "fits_bed_rotated_deg": 0,
    "hole_limit_mm": 3.5,
    "islands": 0,
    "layers": 400,
    "min_holes_per_cavity": 0,
    "min_wall_mm": 1.996,
    "opening_loss_mm": 0,
    "opening_target": 2,
    "peel_area_max_mm2": 113.317,
    "peel_layer": 59,
    "peel_z_mm": 2.92,
    "printer": "printer:sla_generic_msla",
    "size_mm": [
      20,
      20,
      20
    ],
    "trapped_volume_mm3": 2140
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
        "code": "SLA_TRAPPED",
        "extent": [
          0,
          0,
          10,
          0,
          0,
          10
        ],
        "hint": "Trapped resin. Review drain count, opening size and orientation for each cavity.",
        "ref": "hollow_sphere.inner",
        "sev": "fail",
        "size": 2136.25,
        "z_mm": [
          10,
          10
        ]
      }
    ]
  },
  "method": "voxel",
  "more": [
    "data.cavity_details"
  ],
  "ok": true,
  "op": "check.sla@1.3.0",
  "summary": "FAIL islands 0; trapped 2136 mm3; drain holes 0, min 0 per cavity; wall 2 mm; peel 113.3 mm2",
  "verdict": "fail",
  "warn": [
    {
      "code": "W_CHECK_DEFAULT_PRINTER",
      "msg": "the default printer printer:fdm_generic_0.4 is a fdm printer; check.sla used printer:sla_generic_msla"
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `trapped_volume_mm3` | 2144.66 | 110.0 |
| `cavities` | 1 | 0 |
| `min_holes_per_cavity` | 0 | 0 |

## Example 2

A 10 mm cube has a 100 square millimetre cross-section and exceeds the given limit.

Pass this object to the MCP tool `cad_call`. For `cadforai check.sla --json -` send just `params` on stdin.

```json
{
  "op": "check.sla",
  "params": {
    "max_peel_area_mm2": 90,
    "model": "fixture:cube",
    "required_openings": 2
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `peel_area_max_mm2` | 100 | 1e-06 |
| `peel_margin_mm2` | -10 | 1e-06 |
| `layers` | 200 | 0 |

## Verification

- [`tests/ops/check/test_process_envelopes.py::test_print_size_and_rotation`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_process_envelopes.py)
- [`tests/ops/check/test_sla.py::test_hollow_sphere_traps_its_void`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sla.py)
- [`tests/ops/check/test_sla.py::test_two_drain_holes_drain_it`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sla.py)
- [`tests/ops/check/test_cavity_outlets.py::test_holes_are_checked_on_each_chamber`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_cavity_outlets.py)
- [`tests/ops/check/test_sla.py::test_upside_down_cup_is_a_cup`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sla.py)
- [`tests/ops/check/test_sla.py::test_floating_sphere_is_an_island`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sla.py)
- [`tests/ops/check/test_sla.py::test_peel_area_and_walls`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sla.py)
- [`tests/ops/check/test_sla.py::test_peel_budget_locates_a_raised_flange`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sla.py)
- [`tests/ops/check/test_cavity_outlets.py::test_explicit_outlet_requirement_and_diameter_loss`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_cavity_outlets.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.sla --format json`
