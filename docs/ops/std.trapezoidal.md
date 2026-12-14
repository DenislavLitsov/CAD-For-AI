# std.trapezoidal

Make a metric trapezoidal external thread (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `any`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `spec` | `str` | `"Tr8x2"` | thread designation with nominal diameter and pitch. |
| `length_mm` | `float mm >0` | `50` | threaded length. |
| `kernel` | `mesh\|brep` | `"mesh"` | mesh or B-rep output. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `d_mm` | mm | scalar | major diameter |
| `pitch_mm` | mm | scalar | axial thread pitch |
| `d2_mm` | mm | scalar | pitch diameter |
| `d3_mm` | mm | scalar | minor diameter of the external thread |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

ISO 2904, basic pitch diameter d2 = d - P / 2 = 8 - 2 / 2 mm

```json
{
  "expect": {
    "d2_mm": [
      7,
      1e-06
    ],
    "d_mm": [
      8,
      1e-06
    ],
    "pitch_mm": [
      2,
      1e-06
    ]
  },
  "params": {
    "spec": "Tr8x2"
  }
}
```

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.trapezoidal --format json`
