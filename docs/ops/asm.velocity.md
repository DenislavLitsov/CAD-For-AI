# asm.velocity

Find a point's instantaneous velocity for one moving joint at home.

**Stable** · version 1.0.0

Accepted model kinds include asm.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `asm` | `AsmIn` | required | assembly at its home pose. |
| `joint` | `str` | required | driving joint. |
| `rate` | `str` | required | signed angular or linear speed with units, for example 60 deg/s or 2 mm/s. |
| `part` | `str` | required | part carrying the point. |
| `point_mm` | `tuple[float, float, float] mm` | required | location in the home assembly frame. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `speed_mm_s` | mm_s | scalar | magnitude of the point velocity |
| `velocity_mm_s` | mm_s | vec3 | point velocity in assembly coordinates |

## Interpretation

One independent rate at the saved home pose. Driven coordinates follow their couplings.
The point is in assembly coordinates. Use asm.pose first to evaluate a different pose.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_REF_NOT_FOUND`, `E_UNIT_DIMENSION`, `E_UNIT_UNKNOWN`.

## Example 1

radius 170 - 120 = 50 mm, omega = pi/3 rad/s, v = omega cross r along +y

Pass this object to the MCP tool `cad_call`. For `cadforai asm.velocity --json -` send just `params` on stdin.

```json
{
  "op": "asm.velocity",
  "params": {
    "asm": "fixture:asm_four_bar",
    "joint": "rocker",
    "part": "rocker",
    "point_mm": [
      170,
      0,
      0
    ],
    "rate": "60 deg/s"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-09
  },
  "data": {
    "speed_mm_s": 52.36,
    "velocity_mm_s": [
      0,
      52.36,
      0
    ]
  },
  "method": "analytic",
  "ok": true,
  "op": "asm.velocity@1.0.0",
  "summary": "speed_mm_s 52.36, velocity_mm_s (0, 52.36, 0)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `speed_mm_s` | 52.35987755983 | 5.235987755982999e-05 |
| `velocity_mm_s[1]` | 52.35987755983 | 5.235987755982999e-05 |

## Verification

- [`tests/ops/asm/test_mechanisms.py::test_velocity`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_mechanisms.py)
- [`tests/ops/asm/test_mechanisms.py::test_velocity_from_coupling`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_mechanisms.py)
- [`tests/ops/asm/test_mechanisms.py::test_rate_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_mechanisms.py)

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.velocity --format json`
