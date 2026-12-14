# std.key

Select and model a parallel key for a shaft (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `shaft_d_mm` | `float mm >0` | required | nominal shaft diameter. |
| `standard` | `str` | `"DIN6885A"` | parallel key standard and form. |
| `length_mm` | `float mm >0 \| None` | `null` | key length, default selected from the standard. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `b_mm` | mm | scalar | key width |
| `h_mm` | mm | scalar | key height |
| `t1_mm` | mm | scalar | depth of the shaft keyway |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

DIN 6885 form A, 17 < shaft diameter <= 22 mm, 6 x 6 mm key and 3.5 mm shaft keyway

```json
{
  "expect": {
    "b_mm": [
      6,
      0
    ],
    "h_mm": [
      6,
      0
    ],
    "t1_mm": [
      3.5,
      0
    ]
  },
  "params": {
    "shaft_d_mm": 20
  }
}
```

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.key --format json`
