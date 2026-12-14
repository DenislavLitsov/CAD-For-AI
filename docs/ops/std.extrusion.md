# std.extrusion

Extrude a standard profile and report section properties (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `profile` | `str` | `"square20"` | section designation, with square20 denoting a solid 20 mm square. |
| `length_mm` | `float mm >0` | `100` | extrusion length. |
| `material` | `ProfileRef \| None` | `null` | optional material profile for calculating mass. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | profile cross-sectional area |
| `ixx_mm4` | mm4 | scalar | second moment of area about the centroidal x axis |
| `mass_g` | g | scalar | mass for the selected material |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

solid square of side 20 mm, A = 20^2 and Ixx = 20^4 / 12

```json
{
  "expect": {
    "area_mm2": [
      400,
      1e-06
    ],
    "ixx_mm4": [
      13333.333333333,
      1e-06
    ]
  },
  "params": {
    "length_mm": 100,
    "profile": "square20"
  }
}
```

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.extrusion --format json`
