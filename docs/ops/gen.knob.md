# gen.knob

A knob for a round shaft, plain, knurled or fluted (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `d_mm` | `float mm >0` | required | outer diameter. |
| `h_mm` | `float mm >0` | required | height. |
| `shaft_d_mm` | `float mm >0` | required | bore diameter (through). |
| `grip` | `none\|knurl\|flutes` | `"none"` | none, knurl (a diamond pattern) or flutes (axial grooves). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the knob |

## Interpretation

Printed bore-up; the bore is shaft_d_mm as given (pass the shaft plus the fit you want).

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a plain d20 h10 cylinder with a d6 bore: pi (10^2 - 3^2) 10 = 2858.849 mm3

```json
{
  "expect": {
    "volume_mm3": [
      2858.849314766712,
      0.001
    ]
  },
  "params": {
    "d_mm": 20,
    "h_mm": 10,
    "shaft_d_mm": 6
  }
}
```

[Related operations](../capabilities.md#gen) · [Agent guide](../agent-guide.md) · `cadforai describe gen.knob --format json`
