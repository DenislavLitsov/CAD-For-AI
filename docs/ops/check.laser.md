# check.laser

Check laser-cut contours, web spacing, kerf and estimated cutting time.

**Beta** · version 1.0.0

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

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `open_contours` | count | scalar | unclosed paths |
| `duplicate_segments` | count | scalar | repeated straight segments after curve sampling |
| `intersections` | count | scalar | self-crossings and touching paths |
| `min_feature_mm` | mm | scalar | narrowest complete outline across flats |
| `min_web_mm` | mm | scalar | minimum separation of distinct paths |
| `min_hole_d_mm` | mm | scalar | smallest opening across flats |
| `kerf_mm` | mm | scalar | profile cut width |
| `cut_length_mm` | mm | scalar | total path length, duplicates included |
| `pierces` | count | scalar | one per joined path |
| `est_time_s` | s | scalar | travel along paths plus pierces, excluding repositioning |

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_PROFILE_INVALID`, `E_PARAM_CONFLICT`, `W_ESTIMATE`, `LASER_OPEN`, `LASER_DUPLICATE`, `LASER_CROSSING`, `LASER_SMALL_FEATURE`, `LASER_THIN_WEB`, `LASER_SMALL_HOLE`.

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
    "cut_length_mm": 200,
    "duplicate_segments": 0,
    "est_time_s": 20.3,
    "intersections": 0,
    "kerf_mm": 0.2,
    "min_feature_mm": 50,
    "min_hole_d_mm": null,
    "min_web_mm": null,
    "open_contours": 0,
    "pierces": 1
  },
  "method": "estimate",
  "ok": true,
  "op": "check.laser@1.0.0",
  "summary": "200 mm cut, 1 pierces, 0 open, 0 duplicates, 0 issues",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `kerf_mm` | 0.2 | 0 |
| `cut_length_mm` | 200 | 1e-06 |

## Verification

- [`tests/ops/check/test_laser.py::test_square`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_laser.py)
- [`tests/ops/check/test_laser.py::test_open`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_laser.py)
- [`tests/ops/check/test_laser.py::test_section`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_laser.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.laser --format json`
