# arch.slab

A floor or roof slab from its plan outline.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `outline_mm` | `list[tuple[float, float]]` | required | plan outline (x, y), any orientation. |
| `thickness_mm` | `float mm >0` | required | slab thickness, downwards from z = 0. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | plan area of the slab |
| `volume_mm3` | mm3 | scalar | slab volume |

## Interpretation

Produces a B-rep solid. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a 10 x 8 m slab 200 thick: 10000 x 8000 x 200 = 1.6e10 mm3

```json
{
  "expect": {
    "area_mm2": [
      80000000.0,
      1e-09
    ],
    "volume_mm3": [
      16000000000.0,
      1e-09
    ]
  },
  "params": {
    "outline_mm": [
      [
        0,
        0
      ],
      [
        10000,
        0
      ],
      [
        10000,
        8000
      ],
      [
        0,
        8000
      ]
    ],
    "thickness_mm": 200
  }
}
```

[Related operations](../capabilities.md#arch) · [Agent guide](../agent-guide.md) · `cadforai describe arch.slab --format json`
