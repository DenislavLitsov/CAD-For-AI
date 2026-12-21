# check.thermoform

Vacuum-forming check: areal draw ratio against the blank and the thinnest formed wall.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the mould (the formed shape). |
| `sheet_mm` | `tuple[float, float] mm` | required | the blank's size in x and y. |
| `draw_ratio_max` | `float` | `3.0` | the largest areal draw ratio the sheet takes. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `formed_mm2` | mm2 | scalar | mold skin area |
| `blank_mm2` | mm2 | scalar | supplied sheet area |
| `fits_blank` | bool | scalar | XY part within available sheet |
| `undercut_mm2` | mm2 | scalar | down-facing surface away from base |
| `thinnest_at_mm` | mm | vec3 | centroid of estimated thinnest region |
| `uniform_thickness_ratio` | ratio | scalar | uniform thinning estimate |
| `draw_ratio` | ratio | scalar | areal draw ratio: formed area / blank area |
| `min_thickness_ratio` | ratio | scalar | thinnest formed wall / sheet thickness |

## Interpretation

Excludes the bottom plane. A free-edge conformal map provides a geometric thinning estimate (W_ESTIMATE).
Check the ratio, negative draw and blank fit separately. Friction, temperature and clamping are excluded.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PROFILE_INVALID`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`, `E_TOO_LARGE`, `W_LOW_RESOLUTION`, `W_ESTIMATE`, `THERMOFORM_UNDERCUT`.

## Example 1

a 100 x 100 x 50 box mould from a 100 x 100 blank: (100^2 + 4 x 100 x 50) / 100^2 = 3.0

Pass this object to the MCP tool `cad_call`. For `cadforai check.thermoform --json -` send just `params` on stdin.

```json
{
  "op": "check.thermoform",
  "params": {
    "model": "fixture:box:x_mm=100,y_mm=100,z_mm=50",
    "sheet_mm": [
      100,
      100
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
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
        "thermoform.draw_ratio",
        "near",
        3,
        3,
        0
      ],
      [
        "thermoform.fits_blank",
        "pass",
        true,
        true,
        null
      ],
      [
        "thermoform.undercut_mm2",
        "pass",
        0,
        0,
        0
      ]
    ]
  },
  "data": {
    "blank_mm2": 10000,
    "draw_ratio": 3,
    "fits_blank": true,
    "formed_mm2": 30000,
    "min_thickness_ratio": 0.2449,
    "thinnest_at_mm": [
      -50,
      -16.667,
      33.333
    ],
    "undercut_mm2": 0,
    "uniform_thickness_ratio": 0.3333
  },
  "method": "estimate",
  "ok": true,
  "op": "check.thermoform@1.0.0",
  "summary": "draw 3, formed area 30000 mm2, estimated thinning (estimate)",
  "verdict": "warn",
  "warn": [
    {
      "code": "W_ESTIMATE",
      "msg": "Local thickness assumes a free-edge area map, constant material volume and no temperature or friction effects."
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `draw_ratio` | 3.0 | 3e-06 |

## Verification

- [`tests/ops/check/test_processes.py::test_thermoform`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)
- [`tests/ops/check/test_processes.py::test_invalid_process`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.thermoform --format json`
