# fit.check

Check two cylindrical diameters against an ISO 286 fit.

**Beta** · version 1.2.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `hole` | `OneFace` | required | inside wall selector. |
| `shaft` | `OneFace` | required | outside wall selector. |
| `fit` | `str` | `"H7/g6"` | hole/shaft tolerance classes. |
| `nominal_mm` | `float mm >0 \| None` | `null` | drawing size. Defaults to hole rounded to the nearest whole mm above 0. |
| `basis` | `fit\|surface` | `"fit"` | fit uses fitted diameters. Surface checks twice the radial extrema on each selected wall. |
| `hole_variation_mm` | `float mm >=0` | `0.0` | symmetric change in hole diameter, each way. |
| `shaft_variation_mm` | `float mm >=0` | `0.0` | symmetric change in shaft diameter, each way. |
| `axis_offset_mm` | `float mm >=0` | `0.0` | maximum radial separation of parallel axes. A supplied allowance, not measured placement. |
| `min_radial_gap_mm` | `float mm >=0 \| None` | `null` | optionally require this much clearance after size variation and offset. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `hole_d_mm` | mm | scalar | measured hole diameter |
| `shaft_d_mm` | mm | scalar | measured shaft diameter |
| `nominal_mm` | mm | scalar | basic size used for ISO limits |
| `hole_ok` | bool | scalar | hole within its limits |
| `shaft_ok` | bool | scalar | shaft within its limits |
| `clearance_mm` | mm | scalar | diametral gap, negative for interference |
| `basis` | enum | scalar | fitted diameters or wall surface ranges used for checks |
| `hole_limits_mm` | mm | vec2 | permitted hole diameter limits |
| `shaft_limits_mm` | mm | vec2 | permitted shaft diameter limits |
| `hole_surface_mm` | mm | vec2 | twice minimum and maximum radius on the selected inside wall |
| `shaft_surface_mm` | mm | vec2 | twice minimum and maximum radius on the selected outside wall |
| `hole_range_mm` | mm | vec2 | hole range checked, including supplied variation |
| `shaft_range_mm` | mm | vec2 | shaft range checked, including supplied variation |
| `clearance_range_mm` | mm | vec2 | conservative diametral difference for the checked ranges |
| `hole_margin_mm` | mm | scalar | least signed distance of the hole range from either diameter limit |
| `shaft_margin_mm` | mm | scalar | least signed distance of the shaft range from either diameter limit |
| `axis_offset_mm` | mm | scalar | supplied upper bound on parallel-axis offset |
| `radial_gap_range_mm` | mm | vec2 | signed radial gap bounds including the offset allowance |
| `radial_margin_mm` | mm | scalar | lower radial bound minus requested clearance, null without a requirement |

## Interpretation

Use nominal_mm from the drawing. clearance_mm always describes the fitted cylinders.
Check actual placement separately. With no radial requirement only the size checks determine the verdict.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `W_ESTIMATE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai fit.check --json -` send just `params` on stdin.

```json
{
  "op": "fit.check",
  "params": {
    "hole": "fixture:tube:id_mm=10::tube.inner",
    "nominal_mm": 10,
    "shaft": "fixture:cylinder:r_mm=4.996::cylinder.wall"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 2e-09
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
        "fit.hole_ok",
        "pass",
        true,
        true,
        null
      ],
      [
        "fit.shaft_ok",
        "pass",
        true,
        true,
        null
      ]
    ]
  },
  "data": {
    "axis_offset_mm": 0,
    "basis": "fit",
    "clearance_mm": 0.008,
    "clearance_range_mm": [
      0.008,
      0.008
    ],
    "hole_d_mm": 10,
    "hole_limits_mm": [
      10,
      10.015
    ],
    "hole_margin_mm": 0,
    "hole_ok": true,
    "hole_range_mm": [
      10,
      10
    ],
    "hole_surface_mm": [
      9.99,
      10
    ],
    "nominal_mm": 10,
    "radial_gap_range_mm": [
      0.004,
      0.004
    ],
    "radial_margin_mm": null,
    "shaft_d_mm": 9.992,
    "shaft_limits_mm": [
      9.986,
      9.995
    ],
    "shaft_margin_mm": 0.003,
    "shaft_ok": true,
    "shaft_range_mm": [
      9.992,
      9.992
    ],
    "shaft_surface_mm": [
      9.974,
      9.992
    ]
  },
  "method": "estimate",
  "ok": true,
  "op": "fit.check@1.2.0",
  "summary": "10 H7/g6 fitted gap 0.008 mm, hole ok, shaft ok (estimate)",
  "verdict": "pass",
  "warn": [
    {
      "code": "W_ESTIMATE",
      "msg": "The fitted hole passes but its facets cross a size limit. Check basis=surface."
    },
    {
      "code": "W_ESTIMATE",
      "msg": "The fitted shaft passes but its facets cross a size limit. Check basis=surface."
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `clearance_mm` | 0.008 | 1e-06 |

## Example 2

apply independent diameter variation to the faceted wall range

Pass this object to the MCP tool `cad_call`. For `cadforai fit.check --json -` send just `params` on stdin.

```json
{
  "op": "fit.check",
  "params": {
    "basis": "surface",
    "hole": "fixture:tube:id_mm=10.008,segments=256::tube.inner",
    "hole_variation_mm": 0.003,
    "nominal_mm": 10,
    "shaft": "fixture:cylinder:r_mm=4.995,segments=256::cylinder.wall",
    "shaft_variation_mm": 0.002
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `clearance_mm` | 0.018 | 1e-07 |
| `clearance_range_mm[0]` | 0.0122464 | 1e-06 |

## Example 3

Both fitted diameters meet their limits, but the offset leaves less than the required radial gap.

Pass this object to the MCP tool `cad_call`. For `cadforai fit.check --json -` send just `params` on stdin.

```json
{
  "op": "fit.check",
  "params": {
    "axis_offset_mm": 0.006,
    "hole": "fixture:tube:id_mm=10.008::tube.inner",
    "min_radial_gap_mm": 0.004,
    "nominal_mm": 10,
    "shaft": "fixture:cylinder:r_mm=4.995::cylinder.wall"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `clearance_mm` | 0.018 | 1e-08 |
| `radial_gap_range_mm[0]` | 0.003 | 1e-08 |
| `radial_margin_mm` | -0.001 | 1e-08 |

## Verification

- [`tests/ops/fit/test_check.py::test_conforming`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_check.py)
- [`tests/ops/fit/test_check.py::test_polygon_envelope`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_check.py)
- [`tests/ops/fit/test_check.py::test_variation_at_limits`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_check.py)
- [`tests/ops/fit/test_check.py::test_radial_clearance_consumes_the_full_axis_offset`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_check.py)
- [`tests/ops/fit/test_check.py::test_radial_allowance_does_not_double_count_diameter_variation`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_check.py)
- [`tests/integration/test_imported_features.py::test_imported_fit_lower_bound_matches_nearest_brep_points`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_imported_features.py)

[Related operations](../capabilities.md#fit) · [Agent guide](../agent-guide.md) · `cadforai describe fit.check --format json`
