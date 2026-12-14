# part.surface_fill

Fill a closed boundary of edges with a smooth surface patch (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `boundary` | `EdgeSel` | required | closed chain of edges (sketch entities or model edges). |
| `model` | `BrepIn \| None` | `null` | the B-rep the boundary belongs to, sewn to the patch when given. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | area of the filled surface |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a planar 10 x 10 square boundary fills with its plane: 10 x 10 = 100

```json
{
  "expect": {
    "area_mm2": [
      100.0,
      1e-06
    ]
  },
  "params": {
    "boundary": "fixture:part_rect:w_mm=10,h_mm=10::all"
  }
}
```

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.surface_fill --format json`
