# draw.gdt

Add geometric tolerance frames (ISO 1101) for named model faces to a drawing.

**Reserved interface. A provider is required before this operation can run.** · version 0.1.0

Creates geometry from input parameters.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `target` | `FlatIn` | required | the drawing of the model. |
| `model` | `BrepIn` | required | the B-rep the frames refer to. |
| `frames` | `list[dict]` | required | [{kind (flatness, position, ...), value_mm, ref (face name), datums}]. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `frames` | table | table | frames placed, one row each: kind value_mm ref |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

one flatness frame of 0.05 mm on the bracket's plate.end is placed once and echoes its value

```json
{
  "expect": {
    "frames[0].kind": [
      "flatness",
      0.0
    ],
    "frames[0].value_mm": [
      0.05,
      1e-09
    ]
  },
  "params": {
    "frames": [
      {
        "kind": "flatness",
        "ref": "plate.end",
        "value_mm": 0.05
      }
    ],
    "model": "fixture:bracket",
    "target": "fixture:sketch_plate"
  }
}
```

[Related operations](../capabilities.md#draw) · [Agent guide](../agent-guide.md) · `cadforai describe draw.gdt --format json`
