# fit.check

Check two cylindrical diameters against an ISO 286 fit.

**Beta** · version 1.1.0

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

## Interpretation

Checks size only. Use nominal_mm from the drawing. clearance_mm always describes the fitted cylinders.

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
    "shaft_d_mm": 9.992,
    "shaft_limits_mm": [
      9.986,
      9.995
    ],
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
  "op": "fit.check@1.1.0",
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

## Verification

- [`tests/ops/fit/test_check.py::test_conforming`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_check.py)
- [`tests/ops/fit/test_check.py::test_polygon_envelope`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_check.py)
- [`tests/ops/fit/test_check.py::test_variation_at_limits`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_check.py)

[Related operations](../capabilities.md#fit) · [Agent guide](../agent-guide.md) · `cadforai describe fit.check --format json`
