# arch.opening

Cut a door or window opening through a wall.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `wall` | `BrepIn` | required | the wall solid. |
| `at_mm` | `tuple[float, float] mm` | required | centre of the opening along the wall (from the wall's middle) and its sill height. |
| `width_mm` | `float mm >0` | required | opening width. |
| `height_mm` | `float mm >0` | required | opening height above the sill. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `removed_mm3` | mm3 | scalar | volume cut out of the wall |

## Interpretation

Produces the cut B-rep. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a 900 x 2100 door through a 200 thick wall: 900 x 2100 x 200 = 3.78e8 mm3

```json
{
  "expect": {
    "removed_mm3": [
      378000000.0,
      1e-09
    ]
  },
  "params": {
    "at_mm": [
      0,
      0
    ],
    "height_mm": 2100,
    "wall": "fixture:box:x_mm=3000,y_mm=200,z_mm=2500,kernel=brep",
    "width_mm": 900
  }
}
```

[Related operations](../capabilities.md#arch) · [Agent guide](../agent-guide.md) · `cadforai describe arch.opening --format json`
