# check.cnc

Can it be milled on 3 axes? Access per setup, inner radii, pockets, walls, holes.

**Stable** · version 1.3.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part (a B-rep keeps its names). |
| `machine` | `ProfileRef` | `"machine:cnc_3axis_generic"` | CNC machine profile. |
| `setups` | `list[str]` | `["-z"]` | tool directions, spindle to tip: -z (from above) ... or "0,0,-1". |
| `tools` | `list[ProfileRef] \| None` | `null` | tool profiles (default the machine's). |
| `require_drill_reach` | `bool` | `false` | require a listed drill with sufficient flute length for each recognised hole. |
| `stock_allowance_mm` | `float mm >=0` | `0` | extra stock on each side of the part in each setup. |
| `fixture_reserve_mm` | `tuple[float, float, float] mm` | `[0, 0, 0]` | total X, Y and Z travel set aside for fixtures and holder clearance, counted once. |
| `drill_extra_mm` | `float mm >=0` | `0` | extra flute length required beyond each measured depth, for example for breakthrough. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `machine` | ref | scalar | effective machine profile |
| `travel_mm` | mm | vec3 | available X, Y and Z motion, null when absent |
| `usable_travel_mm` | mm | vec3 | travel after stock and fixture reservations, null without travel |
| `fixture_reserve_mm` | mm | vec3 | total reserved machine travel along X, Y and Z |
| `stock_allowance_mm` | mm | scalar | uniform material allowance on each side |
| `drill_extra_mm` | mm | scalar | extra flute length required beyond each measured depth |
| `fits_travel` | bool | scalar | each requested setup fits after an optional in-plane turn, null without travel |
| `setup_travel` | table | table | setup index, spindle direction, aligned extents, initial fit, turn and final fit |
| `inaccessible_area_mm2` | mm2 | scalar | surface no setup reaches (stock faces excluded) |
| `min_inner_radius_mm` | mm | scalar | largest tool radius that cuts every inner corner (null: none) |
| `tool_r_mm` | mm | scalar | radius of the smallest end mill of the tools |
| `max_depth_width_ratio` | ratio | scalar | deepest pocket depth / width (null: no pocket) |
| `thin_wall_min_mm` | mm | scalar | thinnest wall (exact rays across the walls) |
| `deep_holes` | count | scalar | holes deeper than 10 x d (null: measure.features missing) |
| `nonstandard_drills` | count | scalar | holes of no standard or listed drill size (null: as deep_holes) |
| `drill_reach` | table | table | per-hole diameter, depth, matching tool, flute, margin and status |
| `short_drills` | count | scalar | holes deeper than every matching listed flute |
| `unlisted_drills` | count | scalar | recognised holes without a matching listed drill |
| `unknown_reach` | count | scalar | holes with insufficient data to establish drill reach |

## Interpretation

Inaccessible: surface no setup reaches (stock faces excluded). Corners: limit = max(smallest end mill,
machine min_inner_radius_mm). Drill reach compares one-sided depth with listed flute lengths.
The reservation checks extents. Verify actual holder paths, clamping and workholding separately.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PROFILE_INVALID`, `W_CHECK_NO_FEATURES`, `CNC_INACCESSIBLE`, `CNC_INNER_RADIUS`, `CNC_DEEP_POCKET`, `CNC_THIN_WALL`, `CNC_DEEP_HOLE`, `CNC_DRILL_SIZE`, `CNC_TRAVEL`, `CNC_DRILL_REACH`, `CNC_DRILL_UNLISTED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai check.cnc --json -` send just `params` on stdin.

```json
{
  "op": "check.cnc",
  "params": {
    "model": "fixture:pocket_block"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.2,
    "inaccessible_area_mm2": 1e-06,
    "max_depth_width_ratio": 1e-06,
    "min_inner_radius_mm": 0.005,
    "thin_wall_min_mm": 0.001,
    "voxel_mm": 0.4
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
        "cnc.inaccessible_area_mm2",
        "pass",
        0,
        0,
        0
      ],
      [
        "cnc.min_inner_radius_mm",
        "fail",
        0,
        1.5,
        -1.5
      ],
      [
        "cnc.max_depth_width_ratio",
        "warn",
        5,
        4,
        -1
      ],
      [
        "cnc.thin_wall_min_mm",
        "pass",
        10,
        0.8,
        9.2
      ],
      [
        "cnc.deep_holes",
        "pass",
        0,
        0,
        0
      ],
      [
        "cnc.nonstandard_drills",
        "pass",
        0,
        0,
        0
      ],
      [
        "cnc.short_drills",
        "pass",
        0,
        0,
        0
      ],
      [
        "cnc.fits_travel",
        "pass",
        true,
        true,
        null
      ]
    ]
  },
  "data": {
    "deep_holes": 0,
    "drill_extra_mm": 0,
    "fits_travel": true,
    "fixture_reserve_mm": [
      0,
      0,
      0
    ],
    "inaccessible_area_mm2": 0,
    "machine": "machine:cnc_3axis_generic",
    "max_depth_width_ratio": 5,
    "min_inner_radius_mm": 0,
    "nonstandard_drills": 0,
    "setup_travel": {
      "cols": [
        "setup",
        "direction",
        "size_mm",
        "fits_at_zero",
        "turn_deg",
        "fits"
      ],
      "rows": [
        [
          1,
          [
            0,
            0,
            -1
          ],
          [
            30,
            30,
            60
          ],
          true,
          0,
          true
        ]
      ]
    },
    "short_drills": 0,
    "stock_allowance_mm": 0,
    "thin_wall_min_mm": 10,
    "tool_r_mm": 1.5,
    "travel_mm": [
      500,
      400,
      400
    ],
    "unknown_reach": 0,
    "unlisted_drills": 0,
    "usable_travel_mm": [
      500,
      400,
      400
    ]
  },
  "findings": {
    "n": 5,
    "top": [
      {
        "at": [
          -5,
          5,
          35
        ],
        "code": "CNC_INNER_RADIUS",
        "extent": [
          -5,
          5,
          35,
          -5,
          5,
          35
        ],
        "hint": "corner r 0 mm sharper than r 1.5 (3 mm end mill): round it",
        "limit": 1.5,
        "ref": "pocket.side[+y]",
        "sev": "fail",
        "size": 0.483,
        "unit": "mm",
        "value": 0,
        "z_mm": [
          35,
          35
        ]
      },
      {
        "at": [
          -5,
          -5,
          35
        ],
        "code": "CNC_INNER_RADIUS",
        "extent": [
          -5,
          -5,
          35,
          -5,
          -5,
          35
        ],
        "hint": "corner r 0 mm sharper than r 1.5 (3 mm end mill): round it",
        "limit": 1.5,
        "ref": "pocket.side[-y]",
        "sev": "fail",
        "size": 0.483,
        "unit": "mm",
        "value": 0,
        "z_mm": [
          35,
          35
        ]
      },
      {
        "at": [
          5,
          -5,
          35
        ],
        "code": "CNC_INNER_RADIUS",
        "extent": [
          5,
          -5,
          35,
          5,
          -5,
          35
        ],
        "hint": "corner r 0 mm sharper than r 1.5 (3 mm end mill): round it",
        "limit": 1.5,
        "ref": "pocket.side[+x]",
        "sev": "fail",
        "size": 0.483,
        "unit": "mm",
        "value": 0,
        "z_mm": [
          35,
          35
        ]
      }
    ]
  },
  "method": "voxel",
  "more": [
    "data.drill_reach"
  ],
  "ok": true,
  "op": "check.cnc@1.3.0",
  "summary": "FAIL inaccessible 0 mm2; inner r 0 mm (min 1.5); pocket 5 x width; wall 10 mm",
  "verdict": "fail"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `max_depth_width_ratio` | 5.0 | 1e-06 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai check.cnc --json -` send just `params` on stdin.

```json
{
  "op": "check.cnc",
  "params": {
    "model": "fixture:t_slot"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `inaccessible_area_mm2` | 1120.0 | 20.0 |

## Example 3

Check the four 5 mm through holes against the selected drill's listed flute length.

Pass this object to the MCP tool `cad_call`. For `cadforai check.cnc --json -` send just `params` on stdin.

```json
{
  "op": "check.cnc",
  "params": {
    "model": "fixture:plate_holes",
    "require_drill_reach": true,
    "tools": [
      "tool:endmill_3",
      "tool:drill_5"
    ]
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `short_drills` | 0 | 0 |
| `unlisted_drills` | 0 | 0 |
| `unknown_reach` | 0 | 0 |
| `drill_reach[0].depth_mm` | 5 | 1e-06 |

## Example 4

Reserve machine travel and compare each 5 mm depth plus 2 mm with the 52 mm flute.

Pass this object to the MCP tool `cad_call`. For `cadforai check.cnc --json -` send just `params` on stdin.

```json
{
  "op": "check.cnc",
  "params": {
    "drill_extra_mm": 2,
    "fixture_reserve_mm": [
      10,
      20,
      30
    ],
    "model": "fixture:plate_holes",
    "require_drill_reach": true,
    "stock_allowance_mm": 1
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `usable_travel_mm[2]` | 368 | 1e-08 |
| `drill_reach[0].margin_mm` | 45 | 1e-06 |

## Verification

- [`tests/ops/check/test_cnc.py::test_thin_wall`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_cnc.py)
- [`tests/ops/check/test_cnc.py::test_deep_pocket_ratio`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_cnc.py)
- [`tests/ops/check/test_cnc.py::test_t_slot_inaccessible_surface`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_cnc.py)
- [`tests/ops/check/test_cnc.py::test_sharp_pocket_corners_against_a_4mm_tool`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_cnc.py)
- [`tests/ops/check/test_cnc.py::test_holes_through_measure_features`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_cnc.py)
- [`tests/ops/check/test_cnc.py::test_setup_travel_is_checked_in_each_spindle_frame`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_cnc.py)
- [`tests/ops/check/test_cnc_reach.py::test_drill_length_against_four_real_holes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_cnc_reach.py)
- [`tests/ops/check/test_cnc_reach.py::test_fixture_reserve_and_drill_allowance`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_cnc_reach.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.cnc --format json`
