# part.move_face

Move a planar face along its normal and let the neighbours follow (direct edit, planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `face` | `OneFace` | required | one planar face. |
| `distance_mm` | `float mm` | required | distance along the outward normal (negative: into the material). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the result |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

plate.end of the 60 x 40 x 8 plate moved by +2 along its normal: 60 x 40 x 10 = 24000

```json
{
  "expect": {
    "volume_mm3": [
      24000.0,
      1e-06
    ]
  },
  "params": {
    "distance_mm": 2,
    "face": "plate.end",
    "model": "fixture:part_plate"
  }
}
```

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.move_face --format json`
