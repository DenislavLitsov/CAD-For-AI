# print.split_for_bed

Cut a model too large for the bed into pieces that fit, with glue joints (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part (a B-rep is tessellated). |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | printer profile whose bed_mm the pieces must fit. |
| `joint` | `flat\|dowel` | `"flat"` | flat cut faces, or dowel holes in each cut face (pins printed separately). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `parts` | count | scalar | pieces the model is cut into |
| `volume_mm3` | mm3 | scalar | summed volume of the pieces (the model's) |

## Interpretation

Cuts across the longest axis at the fewest planes that make every piece fit (print.place's fit test); each
piece is models.part<k> with its cut faces named <feature>.cut[<k>].

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

volume conserved: 400 x 40 x 10; 400 mm over a 220 (or 250) mm bed -> ceil(400 / 220) = 2 pieces

```json
{
  "expect": {
    "parts": [
      2.0,
      0.0
    ],
    "volume_mm3": [
      160000.0,
      1e-09
    ]
  },
  "params": {
    "model": "fixture:box:x_mm=400,y_mm=40,z_mm=10"
  }
}
```

[Related operations](../capabilities.md#print) · [Agent guide](../agent-guide.md) · `cadforai describe print.split_for_bed --format json`
