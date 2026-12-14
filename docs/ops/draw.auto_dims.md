# draw.auto_dims

Dimension a drawing from the model's defining features (sizes, holes, positions).

**Reserved interface. A provider is required before this operation can run.** · version 0.1.0

Creates geometry from input parameters.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `target` | `FlatIn` | required | the drawing of the model. |
| `model` | `BrepIn` | required | the B-rep whose features are dimensioned. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `dims` | table | table | kind value_mm: overall width and height, then per hole its diameter and x, y from the centre, then rest |
| `fully_dimensioned` | bool | scalar | every defining size of the model is dimensioned |

## Interpretation

dims rows come in a fixed order: overall width, overall height, then for each hole its diameter and its x
and y from the part's centre, then every other size (thickness, radii, ...).

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

the bracket's 60 x 40 plate with a d10 hole 15 from the centre: those sizes come first

```json
{
  "expect": {
    "dims[0].value_mm": [
      60.0,
      1e-09
    ],
    "dims[1].value_mm": [
      40.0,
      1e-09
    ],
    "dims[2].value_mm": [
      10.0,
      1e-09
    ],
    "dims[3].value_mm": [
      15.0,
      1e-09
    ],
    "fully_dimensioned": [
      true,
      0.0
    ]
  },
  "params": {
    "model": "fixture:bracket",
    "target": "fixture:sketch_plate"
  }
}
```

[Related operations](../capabilities.md#draw) · [Agent guide](../agent-guide.md) · `cadforai describe draw.auto_dims --format json`
