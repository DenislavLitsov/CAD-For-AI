# mold.split

Split a mould block into core and cavity around a part along the pull direction.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `pull` | `Dir3` | `"+z"` | mould opening direction. |
| `parting_mm` | `auto \| float mm` | `"auto"` | height of a flat parting plane along pull, or auto (the largest silhouette). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `impression_mm3` | mm3 | scalar | volume the core and cavity enclose together (the part) |

## Interpretation

Produces models.core and models.cavity. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

the impression of core and cavity is the part: 20 x 20 x 10 = 4000 mm3

```json
{
  "expect": {
    "impression_mm3": [
      4000.0,
      1e-06
    ]
  },
  "params": {
    "model": "fixture:box:x_mm=20,y_mm=20,z_mm=10",
    "parting_mm": "auto",
    "pull": "+z"
  }
}
```

[Related operations](../capabilities.md#mold) · [Agent guide](../agent-guide.md) · `cadforai describe mold.split --format json`
