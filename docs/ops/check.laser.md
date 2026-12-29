# check.laser

Check laser-cut contours, web spacing, kerf and estimated cutting time.

**Stable** · version 1.3.0

Accepted model kinds include flat, sketch, brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `target` | `FlatIn \| SolidIn` | required | sketch, flat (CUT, SECTION or VISIBLE) or solid. |
| `cut2d` | `ProfileRef` | `"cut2d:co2_60w_generic"` | process profile. |
| `material` | `ProfileRef \| None` | `null` | explicit stock profile to verify. |
| `thickness_mm` | `float mm >0 \| None` | `null` | stock thickness for profile checks. |
| `plane` | `PlaneSpec \| None` | `null` | solid section, default midway across the thinnest bounding dimension. |
| `kerf_range_mm` | `tuple[float, float] mm \| None` | `null` | measured low and high cut width enclosing the profile kerf. |
| `min_remaining_web_mm` | `float mm >0 \| None` | `null` | required material between distinct paths after the widest cut. |
| `stock_mm` | `tuple[float, float] mm \| None` | `null` | optional blank width and height in the current drawing axes. |
| `edge_margin_mm` | `float mm >=0` | `0` | extra material outside the cut on each edge of the blank. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `open_contours` | count | scalar | unclosed paths |
| `duplicate_segments` | count | scalar | repeated straight segments after curve sampling |
| `intersections` | count | scalar | self-crossings and touching paths |
| `min_feature_mm` | mm | scalar | narrowest complete outline across flats |
| `min_web_mm` | mm | scalar | minimum separation of distinct paths |
| `remaining_web_mm` | mm | scalar | signed web left after one full kerf, null without a measured gap |
| `min_hole_d_mm` | mm | scalar | smallest opening across flats |
| `kerf_mm` | mm | scalar | profile cut width |
| `kerf_range_mm` | mm | vec2 | low and high cut width used for checks |
| `web_range_mm` | mm | vec2 | remaining web at widest and narrowest cut, null without a gap |
| `worst_web_mm` | mm | scalar | least remaining material at maximum kerf, null without a gap |
| `required_stock_mm` | mm | vec2 | current XY extents including maximum kerf and both edge margins |
| `stock_margin_mm` | mm | vec2 | stock width and height less required XY dimensions |
| `fits_stock` | bool | scalar | selected blank can contain the padded cut in this orientation |
| `cut_length_mm` | mm | scalar | total path length, duplicates included |
| `pierces` | count | scalar | one per joined path |
| `cut2d` | ref | scalar | effective cutting profile |
| `size_mm` | mm | vec2 | cut path X and Y extents in the drawing plane |
| `bed_mm` | mm | vec2 | available cutting bed dimensions, null without a profile limit |
| `fits_bed` | bool | scalar | current orientation fits the given cutting bed, null without a bed |
| `fits_bed_rotated_deg` | deg | scalar | in-plane turn suggested in one-degree steps, null if none found |
| `bed_excess_mm` | mm | scalar | maximum bed overshoot at the current orientation |
| `stock_thickness_mm` | mm | scalar | explicit or measured thickness, null when unknown |
| `max_thickness_mm` | mm | scalar | maximum profile thickness, null when unspecified |
| `est_time_s` | s | scalar | travel along paths plus pierces, excluding repositioning |

## Interpretation

Bed limits use path centre lines. Stock size adds one maximum kerf and two margins per axis.
Web assumes symmetric material removal without further path compensation. Check clamps separately.

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_MODEL_INVALID`, `E_PROFILE_INVALID`, `E_PARAM_CONFLICT`, `E_PARAM_RANGE`, `W_ESTIMATE`, `LASER_OPEN`, `LASER_DUPLICATE`, `LASER_CROSSING`, `LASER_SMALL_FEATURE`, `LASER_THIN_WEB`, `LASER_SMALL_HOLE`, `LASER_BED_FIT`, `LASER_THICKNESS`, `LASER_WEB_CONSUMED`, `LASER_WEB_MARGIN`, `LASER_STOCK_MARGIN`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai check.laser --json -` send just `params` on stdin.

```json
{
  "op": "check.laser",
  "params": {
    "target": "fixture:box:x_mm=50,y_mm=50,z_mm=3"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.002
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
        "laser.open_contours",
        "pass",
        0,
        0,
        0
      ],
      [
        "laser.duplicate_segments",
        "pass",
        0,
        0,
        0
      ],
      [
        "laser.intersections",
        "pass",
        0,
        0,
        0
      ],
      [
        "laser.min_feature_mm",
        "pass",
        50,
        0.5,
        49.5
      ]
    ]
  },
  "data": {
    "bed_excess_mm": null,
    "bed_mm": null,
    "cut2d": "cut2d:co2_60w_generic",
    "cut_length_mm": 200,
    "duplicate_segments": 0,
    "est_time_s": 20.3,
    "fits_bed": null,
    "fits_bed_rotated_deg": null,
    "intersections": 0,
    "kerf_mm": 0.2,
    "kerf_range_mm": [
      0.2,
      0.2
    ],
    "max_thickness_mm": null,
    "min_feature_mm": 50,
    "min_hole_d_mm": null,
    "min_web_mm": null,
    "open_contours": 0,
    "pierces": 1,
    "remaining_web_mm": null,
    "required_stock_mm": [
      50.2,
      50.2
    ],
    "size_mm": [
      50,
      50
    ],
    "stock_thickness_mm": 3,
    "web_range_mm": null,
    "worst_web_mm": null
  },
  "method": "estimate",
  "ok": true,
  "op": "check.laser@1.3.0",
  "summary": "200 mm cut, 1 pierces, 0 open, 0 duplicates, 0 issues",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `kerf_mm` | 0.2 | 0 |
| `cut_length_mm` | 200 | 1e-06 |

## Example 2

At maximum cut width the blank falls short by 0.25 mm along X.

Pass this object to the MCP tool `cad_call`. For `cadforai check.laser --json -` send just `params` on stdin.

```json
{
  "op": "check.laser",
  "params": {
    "edge_margin_mm": 2,
    "kerf_range_mm": [
      0.15,
      0.25
    ],
    "stock_mm": [
      54,
      55
    ],
    "target": "fixture:box:x_mm=50,y_mm=50,z_mm=3"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `required_stock_mm[0]` | 54.25 | 1e-06 |
| `stock_margin_mm[0]` | -0.25 | 1e-06 |
| `fits_stock` | False | 0 |

## Example 3

A 5 mm nominal web between concentric contours falls below a 4.9 mm requirement.

Pass this object to the MCP tool `cad_call`. For `cadforai check.laser --json -` send just `params` on stdin.

```json
{
  "op": "check.laser",
  "params": {
    "kerf_range_mm": [
      0.15,
      0.25
    ],
    "min_remaining_web_mm": 4.9,
    "target": "fixture:tube:od_mm=20,id_mm=10,h_mm=2"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `worst_web_mm` | 4.75 | 0.02 |

## Verification

- [`tests/ops/check/test_laser.py::test_square`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_laser.py)
- [`tests/ops/check/test_laser.py::test_open`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_laser.py)
- [`tests/ops/check/test_laser.py::test_section`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_laser.py)
- [`tests/ops/check/test_laser.py::test_cut_bed_checks_actual_arc_extrema`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_laser.py)
- [`tests/ops/check/test_laser.py::test_unknown_stock_cannot_pass_a_thickness_limit`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_laser.py)
- [`tests/ops/check/test_laser.py::test_web_left_after_two_adjacent_cuts`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_laser.py)
- [`tests/ops/check/test_laser.py::test_negative_laser_profile_limits_do_not_pass`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_laser.py)
- [`tests/ops/check/test_laser.py::test_calibrated_kerf_controls_web_and_stock`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_laser.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.laser --format json`
