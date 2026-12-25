# calc.snap_fit

Estimate snap-fit travel and sliding forces for a constant rectangular arm.

**Stable** · version 1.3.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `length_mm` | `float mm >0` | required | flexible arm length. |
| `thickness_mm` | `float mm >0` | required | bending thickness. |
| `width_mm` | `float mm >0` | required | arm width. |
| `strain_limit_pct` | `float pct` | required | allowable strain in percent. |
| `e_mpa` | `float mpa` | required | secant modulus. |
| `deflection_mm` | `float mm \| None` | `null` | travel the catch needs. Without it the strain is not judged. |
| `angle_deg` | `float deg` | `30` | entry ramp. |
| `friction_ratio` | `float ratio` | `0.3` | sliding friction coefficient. |
| `return_angle_deg` | `float deg` | `90` | release ramp. |
| `require_release` | `bool` | `false` | fail a locked return ramp when the clip must be removable. |
| `friction_range` | `tuple[float, float] \| None` | `null` | optional low and high sliding coefficients enclosing friction_ratio. |
| `max_mating_force_n` | `float n \| None` | `null` | optional upper limit on the entry force at the worst friction. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `allowed_deflection_mm` | mm | scalar | tip travel at strain limit |
| `strain_pct` | pct | scalar | root strain at deflection_mm |
| `deflection_force_n` | n | scalar | tip load at deflection_mm |
| `mating_force_n` | n | scalar | insertion force, null if locked |
| `separation_force_n` | n | scalar | release force, null if locked |
| `deflection_mm` | mm | scalar | tip travel evaluated, the allowed one when none was given |
| `remaining_deflection_mm` | mm | scalar | allowed travel less the travel given, null when none was given |
| `entry_locked` | bool | scalar | entry ramp self-locks under the supplied friction |
| `release_locked` | bool | scalar | release ramp self-locks under the supplied friction |
| `locking_angle_deg` | deg | scalar | self-locking threshold in the assumed sliding model |
| `entry_margin_deg` | deg | scalar | locking angle minus entry angle |
| `release_margin_deg` | deg | scalar | locking angle minus release angle |
| `mating_force_range_n` | n | vec2 | insertion force bounds, null if any entry locks |
| `separation_force_range_n` | n | vec2 | release force bounds, null if any exit locks |
| `entry_lock_possible` | bool | scalar | entry locks at the highest supplied friction |
| `release_lock_possible` | bool | scalar | release locks at the highest supplied friction |
| `mating_margin_n` | n | scalar | entry force budget minus maximum sliding force, null if locked |

## Interpretation

Pass deflection_mm to judge a design. Without it the forces are those at the allowed travel and the verdict
is incomplete.
Slender, constant rectangular arm, one stroke. A locked exit is permitted unless require_release is set.
A force range is null if the high end locks. Nominal forces still use friction_ratio.
Supply measured friction bounds and an appropriate strain limit for the intended conditions.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

A 1 mm catch needs 1 mm of travel. Without deflection_mm the reply gives the allowed 1.34 mm and the verdict incomplete, because the strain was not judged.

Pass this object to the MCP tool `cad_call`. For `cadforai calc.snap_fit --json -` send just `params` on stdin.

```json
{
  "op": "calc.snap_fit",
  "params": {
    "deflection_mm": 1,
    "e_mpa": 2000,
    "length_mm": 10,
    "strain_limit_pct": 2,
    "thickness_mm": 1,
    "width_mm": 5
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
        "calc.strain_pct",
        "pass",
        1.493,
        2,
        0.5075
      ],
      [
        "calc.mating_possible",
        "pass",
        true,
        true,
        null
      ]
    ]
  },
  "data": {
    "allowed_deflection_mm": 1.34,
    "deflection_force_n": 2.488,
    "deflection_mm": 1,
    "entry_locked": false,
    "entry_margin_deg": 43.3,
    "locking_angle_deg": 73.3,
    "mating_force_n": 2.64,
    "release_locked": true,
    "release_margin_deg": -16.7,
    "remaining_deflection_mm": 0.34,
    "separation_force_n": null,
    "strain_pct": 1.493
  },
  "method": "estimate",
  "ok": true,
  "op": "calc.snap_fit@1.3.0",
  "summary": "PASS calc.strain_pct 1.493 pct, calc.mating_possible True",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `allowed_deflection_mm` | 1.34 | 0.0001 |
| `strain_pct` | 1.4925 | 0.0001 |
| `mating_force_n` | 2.6397 | 0.0001 |

## Example 2

At the locking angle a removable clip fails the release check.

Pass this object to the MCP tool `cad_call`. For `cadforai calc.snap_fit --json -` send just `params` on stdin.

```json
{
  "op": "calc.snap_fit",
  "params": {
    "deflection_mm": 1,
    "e_mpa": 2000,
    "friction_ratio": 1,
    "length_mm": 10,
    "require_release": true,
    "return_angle_deg": 45,
    "strain_limit_pct": 2,
    "thickness_mm": 1,
    "width_mm": 5
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `locking_angle_deg` | 45 | 1e-08 |
| `release_margin_deg` | 0 | 1e-08 |

## Example 3

At high friction, the predicted insertion force exceeds the budget.

Pass this object to the MCP tool `cad_call`. For `cadforai calc.snap_fit --json -` send just `params` on stdin.

```json
{
  "op": "calc.snap_fit",
  "params": {
    "angle_deg": 0,
    "deflection_mm": 1.34,
    "e_mpa": 2000,
    "friction_range": [
      0.15,
      0.6
    ],
    "length_mm": 10,
    "max_mating_force_n": 1.8,
    "return_angle_deg": 45,
    "strain_limit_pct": 2,
    "thickness_mm": 1,
    "width_mm": 5
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `mating_force_range_n[0]` | 0.5 | 1e-08 |
| `mating_margin_n` | -0.2 | 1e-08 |
| `separation_force_range_n[1]` | 13.333333333333334 | 1e-08 |

## Verification

- [`tests/ops/calc/test_mechanical.py::test_snap_fit`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical.py)
- [`tests/ops/calc/test_reference_models.py::test_snap_ramp_against_force_balance`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_reference_models.py)
- [`tests/ops/calc/test_mechanical_envelopes.py::test_removable_and_permanent_snap_share_the_same_geometry`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical_envelopes.py)
- [`tests/ops/calc/test_design_limits.py::test_snap_force_range_and_lock_transition`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_design_limits.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.snap_fit --format json`
