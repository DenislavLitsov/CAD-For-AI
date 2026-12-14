# std.pulley

Make a synchronous belt pulley with a round bore (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `profile` | `str` | `"GT2"` | belt profile and pitch designation. |
| `teeth` | `int` | `20` | number of teeth. |
| `width_mm` | `float mm >0` | `6` | belt face width. |
| `bore_mm` | `float mm >=0` | `5` | shaft bore diameter, zero for a solid hub. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `pitch_d_mm` | mm | scalar | diameter of the belt pitch circle |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

20 pitches of 2 mm give circumference 40 mm and diameter 40 / pi mm

```json
{
  "expect": {
    "pitch_d_mm": [
      12.7323954474,
      1e-06
    ]
  },
  "params": {
    "profile": "GT2",
    "teeth": 20
  }
}
```

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.pulley --format json`
