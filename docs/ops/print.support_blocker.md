# print.support_blocker

A slicer modifier zone where no support may be generated (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part (a B-rep is tessellated). |
| `region` | `EntitySel` | required | faces or bodies whose bounding box the blocker covers. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `zones` | count | scalar | blocker zones made |
| `volume_mm3` | mm3 | scalar | volume of the blocker zones |

## Interpretation

Like print.zones, the zone is returned as models.zone_<k> with role "modifier" and settings
{"enable_support": false}; slice.run passes it to the slicer.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a blocker box around the whole 10 mm cube: one modifier zone of 10^3 = 1000 mm3

```json
{
  "expect": {
    "volume_mm3": [
      1000.0,
      1e-09
    ],
    "zones": [
      1.0,
      0.0
    ]
  },
  "params": {
    "model": "fixture:cube",
    "region": "all"
  }
}
```

[Related operations](../capabilities.md#print) · [Agent guide](../agent-guide.md) · `cadforai describe print.support_blocker --format json`
