# asm.cam_follower

Sample lift and pressure angle over one revolution of a cam (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `cam` | `ModelRef` | required | cam turning about the origin, with the follower on the +x side for a +z axis. |
| `follower` | `flat\|roller\|knife` | required | style of the translating follower. |
| `axis` | `Dir3` | `"+z"` | rotation axis through the origin. |
| `steps` | `int` | `360` | number of equal angular steps starting at the home position. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `lift_max_mm` | mm | scalar | maximum lift from the lowest follower position |
| `lift` | table | table | angle_deg and lift_mm starting at zero degrees |
| `max_pressure_angle_deg` | deg | scalar | largest absolute pressure angle |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

flat follower at +x, eccentricity 5 mm, lift = 5 (1 - cos theta) reaches 10 mm at 180 deg

```json
{
  "expect": {
    "lift[180].angle_deg": [
      180,
      1e-06
    ],
    "lift[180].lift_mm": [
      10,
      1e-06
    ],
    "lift_max_mm": [
      10,
      1e-06
    ]
  },
  "params": {
    "cam": "fixture:asm_eccentric_cam",
    "follower": "flat"
  }
}
```

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.cam_follower --format json`
