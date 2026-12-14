# std.unc

Make a Unified National Coarse thread and report the dimensions in mm (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `any`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `size` | `str` | `"1/4-20"` | inch designation with threads per inch. |
| `length_mm` | `float mm >0` | `20` | threaded length. |
| `kernel` | `mesh\|brep` | `"mesh"` | mesh or B-rep output. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `d_mm` | mm | scalar | major diameter |
| `pitch_mm` | mm | scalar | axial thread pitch |
| `d2_mm` | mm | scalar | pitch diameter |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

one inch = 25.4 mm, diameter = 25.4 / 4 and pitch = 25.4 / 20

```json
{
  "expect": {
    "d_mm": [
      6.35,
      1e-06
    ],
    "pitch_mm": [
      1.27,
      1e-06
    ]
  },
  "params": {
    "size": "1/4-20"
  }
}
```

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.unc --format json`
