# check.casting

Metal casting check: hot spots (sections that solidify last), the thinnest wall, draft.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the cast part. |
| `pull` | `Dir3` | `"+z"` | the pattern's pull direction. |
| `min_wall_mm` | `float mm >0` | `3` | the thinnest wall that fills; hot spots are inscribed spheres over 1.5 x this. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `hot_spots` | count | scalar | local maxima of the inscribed sphere over 1.5 x min_wall_mm |
| `wall_min_mm` | mm | scalar | thinnest wall |
| `area_below_draft_mm2` | mm2 | scalar | area drafted less than 1 deg against the pull |

## Interpretation

Hot spots are local maxima of the largest inscribed sphere. Reserved contract: plugins implement it.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

largest inscribed sphere: one at the 20 mm cube's centre, r 10; the plate's wall is 5

```json
{
  "expect": {
    "hot_spots": [
      1,
      0.0
    ],
    "wall_min_mm": [
      5.0,
      0.001
    ]
  },
  "params": {
    "min_wall_mm": 3,
    "model": "fixture:cube_on_plate",
    "pull": "+z"
  }
}
```

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.casting --format json`
