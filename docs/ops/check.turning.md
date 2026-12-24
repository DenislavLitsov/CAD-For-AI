# check.turning

Lathe check: is it a solid of revolution about the axis, its stock diameter, undercuts.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `axis` | `Dir3` | `"+z"` | the spindle axis. |
| `axis_origin_mm` | `tuple[float, float, float] mm` | `[0, 0, 0]` | point on the spindle axis. |
| `tol_mm` | `float mm >0` | `0.02` | permitted ring radius range including mesh chord error. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `axis_origin_mm` | mm | vec3 | axis point |
| `axis` | factor | vec3 | spindle direction |
| `radial_error_mm` | mm | scalar | maximum radius range in one ring |
| `profile` | table | table | axial station, ring maximum and minimum radius, radial variation |
| `sampled_bands` | count | scalar | axial bands selected |
| `turnable` | bool | scalar | the part is a solid of revolution about the axis |
| `max_d_mm` | mm | scalar | largest diameter about the axis (the stock diameter) |
| `undercut_area_mm2` | mm2 | scalar | area a lathe tool cannot reach from outside |

## Interpretation

Tests radial variation across axial profile bands, including polygon chord error.
Undercuts use sampled radial rays. Internal boring and cutting tool envelopes are separate considerations.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PROFILE_INVALID`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`, `E_TOO_LARGE`, `W_LOW_RESOLUTION`, `W_ESTIMATE`, `TURNING_PROFILE`, `TURNING_UNDERCUT`.

## Example 1

the axisymmetric profile of d20 x 30 + d10 x 20 about z: turnable, max_d = 20

Pass this object to the MCP tool `cad_call`. For `cadforai check.turning --json -` send just `params` on stdin.

```json
{
  "op": "check.turning",
  "params": {
    "axis": "+z",
    "model": "fixture:stepped_shaft"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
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
        "turning.radial_error_mm",
        "pass",
        0.009518,
        0.02,
        0.01048
      ],
      [
        "turning.undercut_area_mm2",
        "pass",
        0,
        0,
        0
      ]
    ]
  },
  "data": {
    "axis": [
      0,
      0,
      1
    ],
    "axis_origin_mm": [
      0,
      0,
      0
    ],
    "max_d_mm": 20,
    "profile": {
      "cols": [
        "axis_mm",
        "outer_r_mm",
        "inner_r_mm",
        "error_mm"
      ],
      "rows": [
        [
          15,
          10,
          9.99,
          0.009518
        ],
        [
          40,
          5,
          4.991,
          0.009122
        ]
      ]
    },
    "radial_error_mm": 0.009518,
    "sampled_bands": 2,
    "turnable": true,
    "undercut_area_mm2": 0
  },
  "method": "sampled",
  "ok": true,
  "op": "check.turning@1.0.0",
  "summary": "stock diameter 20 mm, max radial variation 0.0095178 mm, 0 mm2 radial undercut",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `turnable` | True | 0 |
| `max_d_mm` | 20.0 | 0.02 |
| `undercut_area_mm2` | 0.0 | 0.0 |

## Verification

- [`tests/ops/check/test_processes.py::test_turning`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)
- [`tests/ops/check/test_processes.py::test_invalid_process`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.turning --format json`
