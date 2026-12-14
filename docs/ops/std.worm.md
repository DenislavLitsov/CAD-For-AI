# std.worm

Calculate the lead and reduction ratio of a worm and wheel (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `module_mm` | `float mm >0` | required | axial module of the worm. |
| `starts` | `int` | required | number of thread starts. |
| `d_mm` | `float mm >0` | required | worm pitch diameter. |
| `wheel_teeth` | `int` | required | tooth count of the wheel. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `lead_angle_deg` | deg | scalar | lead angle at the pitch cylinder |
| `ratio` | factor | scalar | worm speed divided by wheel speed |
| `lead_mm` | mm | scalar | axial advance per turn of the worm |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

one start gives lead 2 pi mm, angle atan(2/20) and reduction 30/1

```json
{
  "expect": {
    "lead_angle_deg": [
      5.7105931375,
      1e-06
    ],
    "lead_mm": [
      6.28318530718,
      1e-06
    ],
    "ratio": [
      30,
      0
    ]
  },
  "params": {
    "d_mm": 20,
    "module_mm": 2,
    "starts": 1,
    "wheel_teeth": 30
  }
}
```

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.worm --format json`
