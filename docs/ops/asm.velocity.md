# asm.velocity

Find a point's instantaneous velocity for one moving joint at home (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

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

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

radius 170 - 120 = 50 mm, omega = pi/3 rad/s, v = omega cross r along +y

```json
{
  "expect": {
    "speed_mm_s": [
      52.35987755983,
      1e-06
    ],
    "velocity_mm_s[1]": [
      52.35987755983,
      1e-06
    ]
  },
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

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.velocity --format json`
