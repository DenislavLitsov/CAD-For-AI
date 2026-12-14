# frame.member

A structural member swept along a path, with its mass and end cut angles.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path_mm` | `list[tuple[float, float, float]]` | required | polyline of the member's axis. |
| `profile` | `str` | required | section designation, e.g. square_tube_20x20x2 (outer x outer x wall, mm). |
| `material` | `ProfileRef` | required | material profile (density_g_cm3). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `length_mm` | mm | scalar | length along the path |
| `mass_g` | g | scalar | member mass |
| `cut_angles_deg` | deg | list | mitre angle at each end |

## Interpretation

Produces a B-rep solid. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

1000 mm of a 20 x 20 x 2 square tube in steel: (400 - 256) mm2 x 1000 mm x 7.85 g/cm3

```json
{
  "expect": {
    "length_mm": [
      1000.0,
      1e-09
    ],
    "mass_g": [
      1130.4,
      1e-06
    ]
  },
  "params": {
    "material": "material:steel_generic",
    "path_mm": [
      [
        0,
        0,
        0
      ],
      [
        1000,
        0,
        0
      ]
    ],
    "profile": "square_tube_20x20x2"
  }
}
```

[Related operations](../capabilities.md#frame) · [Agent guide](../agent-guide.md) · `cadforai describe frame.member --format json`
