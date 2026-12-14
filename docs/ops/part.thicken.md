# part.thicken

Thicken a face or open shell into a solid of constant thickness (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | faces or an open shell. |
| `thickness_mm` | `float mm >0` | required | thickness along the face normals. |
| `both` | `bool` | `false` | thicken thickness_mm / 2 to each side. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the result |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a 20 x 30 planar face thickened by 2: 20 x 30 x 2 = 1200

```json
{
  "expect": {
    "volume_mm3": [
      1200.0,
      1e-06
    ]
  },
  "params": {
    "model": "fixture:part_face:w_mm=20,h_mm=30",
    "thickness_mm": 2
  }
}
```

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.thicken --format json`
