# cam.drill

Drilling cycles for holes, one per hole; through holes drilled past the exit by the tip.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `toolpath`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `holes` | `FaceSel` | required | the hole walls to drill. |
| `tool` | `ProfileRef` | required | drill profile (tool:<id>: d_mm, tip_angle_deg). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `cycles` | count | scalar | drilling cycles |
| `depth_mm` | mm | scalar | drill depth to the tip, through holes include the tip length |

## Interpretation

Produces a toolpath model (process cnc). Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

4 x d5 through a 10 mm plate with a 118 deg drill: 10 + (d/2) / tan(59 deg)

```json
{
  "expect": {
    "cycles": [
      4,
      0.0
    ],
    "depth_mm": [
      11.5021515475689,
      1e-06
    ]
  },
  "params": {
    "holes": "faces(type=cyl)",
    "model": "fixture:drill_plate:n=4,d_mm=5,t_mm=10",
    "tool": "tool:drill_5"
  }
}
```

[Related operations](../capabilities.md#cam) · [Agent guide](../agent-guide.md) · `cadforai describe cam.drill --format json`
