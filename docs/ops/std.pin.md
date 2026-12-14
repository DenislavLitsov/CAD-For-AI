# std.pin

Make a standard cylindrical locating pin (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `standard` | `str` | `"ISO2338"` | pin standard designation. |
| `d_mm` | `float mm >0` | `4` | nominal diameter. |
| `length_mm` | `float mm >0` | `20` | nominal pin length. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | pin volume after end treatments |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

cylinder volume pi x 4^2 x 20 / 4 mm3 with 2 percent allowance for end chamfers

```json
{
  "expect": {
    "volume_mm3": [
      251.327412287,
      0.02
    ]
  },
  "params": {
    "d_mm": 4,
    "length_mm": 20,
    "standard": "ISO2338"
  }
}
```

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.pin --format json`
