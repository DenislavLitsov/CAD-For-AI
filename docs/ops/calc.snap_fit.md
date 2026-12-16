# calc.snap_fit

Estimate snap-fit travel and sliding forces for a constant rectangular arm.

**Beta** · version 1.2.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `length_mm` | `float mm >0` | required | flexible arm length. |
| `thickness_mm` | `float mm >0` | required | bending thickness. |
| `width_mm` | `float mm >0` | required | arm width. |
| `strain_limit_pct` | `float pct` | required | allowable strain in percent. |
| `e_mpa` | `float mpa` | required | secant modulus. |
| `deflection_mm` | `float mm \| None` | `null` | required travel, defaults to limit. |
| `angle_deg` | `float deg` | `30` | entry ramp. |
| `friction_ratio` | `float ratio` | `0.3` | sliding friction coefficient. |
| `return_angle_deg` | `float deg` | `90` | release ramp. |
| `require_release` | `bool` | `false` | fail a locked return ramp when the clip must be removable. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `allowed_deflection_mm` | mm | scalar | tip travel at strain limit |
| `strain_pct` | pct | scalar | root strain |
| `deflection_force_n` | n | scalar | tip load |
| `mating_force_n` | n | scalar | insertion force, null if locked |
| `separation_force_n` | n | scalar | release force, null if locked |
| `deflection_mm` | mm | scalar | tip travel evaluated |
| `remaining_deflection_mm` | mm | scalar | strain-limited travel less required tip travel |
| `entry_locked` | bool | scalar | entry ramp self-locks under the supplied friction |
| `release_locked` | bool | scalar | release ramp self-locks under the supplied friction |
| `locking_angle_deg` | deg | scalar | self-locking threshold in the assumed sliding model |
| `entry_margin_deg` | deg | scalar | locking angle minus entry angle |
| `release_margin_deg` | deg | scalar | locking angle minus release angle |

## Interpretation

Slender, constant rectangular arm. A locked exit is permitted unless require_release is set.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai calc.snap_fit --json -` send just `params` on stdin.

```json
{
  "op": "calc.snap_fit",
  "params": {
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
        2,
        2,
        0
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
    "deflection_force_n": 3.33,
    "deflection_mm": 1.34,
    "entry_locked": false,
    "entry_margin_deg": 43.3,
    "locking_angle_deg": 73.3,
    "mating_force_n": 3.54,
    "release_locked": true,
    "release_margin_deg": -16.7,
    "remaining_deflection_mm": 0,
    "separation_force_n": null,
    "strain_pct": 2
  },
  "method": "estimate",
  "ok": true,
  "op": "calc.snap_fit@1.2.0",
  "summary": "PASS calc.strain_pct 2 pct, calc.mating_possible True",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `allowed_deflection_mm` | 1.34 | 0.0001 |
| `mating_force_n` | 3.537 | 0.001 |

## Example 2

At the locking angle a removable clip fails the release check.

Pass this object to the MCP tool `cad_call`. For `cadforai calc.snap_fit --json -` send just `params` on stdin.

```json
{
  "op": "calc.snap_fit",
  "params": {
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

## Verification

- [`tests/ops/calc/test_mechanical.py::test_snap_fit`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical.py)
- [`tests/ops/calc/test_reference_models.py::test_snap_ramp_against_force_balance`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_reference_models.py)
- [`tests/ops/calc/test_mechanical_envelopes.py::test_removable_and_permanent_snap_share_the_same_geometry`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical_envelopes.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.snap_fit --format json`
