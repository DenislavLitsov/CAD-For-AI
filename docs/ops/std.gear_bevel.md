# std.gear_bevel

Make one bevel gear for a specified shaft angle and mating gear (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `module_mm` | `float mm >0` | required | module at the large end. |
| `teeth` | `int` | required | tooth count of this gear. |
| `mate_teeth` | `int` | required | tooth count of its mate. |
| `shaft_angle_deg` | `float deg` | `90` | included angle of the two axes. |
| `width_mm` | `float mm >0` | `10` | face width measured along the pitch cone. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `pitch_d_mm` | mm | scalar | pitch diameter at the large end |
| `pitch_angle_deg` | deg | scalar | pitch cone half-angle |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

at right angles the pitch cone angle is atan(20/40), diameter = 2 x 20 mm

```json
{
  "expect": {
    "pitch_angle_deg": [
      26.565051177,
      1e-06
    ],
    "pitch_d_mm": [
      40,
      1e-06
    ]
  },
  "params": {
    "mate_teeth": 40,
    "module_mm": 2,
    "teeth": 20
  }
}
```

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.gear_bevel --format json`
