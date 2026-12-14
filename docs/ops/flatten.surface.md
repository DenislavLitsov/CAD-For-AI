# flatten.surface

Flatten faces into a 2D pattern with the strain it needs.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `faces` | `FaceSel` | required | the faces to flatten (developable faces flatten without strain). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | area of the flat pattern |
| `max_strain_pct` | pct | scalar | largest length change of the flattening |

## Interpretation

Produces a flat model (layer OUTLINE). Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a cylinder wall r10 h20 is developable: a 2 pi 10 x 20 rectangle, strain 0

```json
{
  "expect": {
    "area_mm2": [
      1256.6370614359173,
      1e-06
    ],
    "max_strain_pct": [
      0.0,
      1e-06
    ]
  },
  "params": {
    "faces": "cylinder.wall",
    "model": "fixture:cylinder:r_mm=10,h_mm=20,kernel=brep"
  }
}
```

[Related operations](../capabilities.md#flatten) · [Agent guide](../agent-guide.md) · `cadforai describe flatten.surface --format json`
