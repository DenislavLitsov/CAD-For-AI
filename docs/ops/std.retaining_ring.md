# std.retaining_ring

Make a retaining ring and return the shaft groove dimensions (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `standard` | `str` | `"DIN471"` | retaining ring standard designation. |
| `d_mm` | `float mm >0` | `10` | nominal shaft diameter. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `groove_d_mm` | mm | scalar | groove diameter |
| `groove_w_mm` | mm | scalar | groove width |
| `thickness_mm` | mm | scalar | ring thickness |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

DIN 471 row for a nominal shaft diameter of 10 mm

```json
{
  "expect": {
    "groove_d_mm": [
      9.6,
      1e-06
    ],
    "thickness_mm": [
      1,
      0
    ]
  },
  "params": {
    "d_mm": 10,
    "standard": "DIN471"
  }
}
```

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.retaining_ring --format json`
