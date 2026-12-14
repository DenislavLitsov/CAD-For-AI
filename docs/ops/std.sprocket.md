# std.sprocket

Make a roller-chain sprocket from a chain designation (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `chain` | `str` | `"08B"` | roller chain size designation. |
| `teeth` | `int` | `20` | number of teeth. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `pitch_d_mm` | mm | scalar | diameter through the chain roller centres |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

ISO 606 08B pitch 12.7 mm is a chord of the pitch circle, d = 12.7 / sin(180 deg / 20)

```json
{
  "expect": {
    "pitch_d_mm": [
      81.184155913,
      1e-06
    ]
  },
  "params": {
    "chain": "08B",
    "teeth": 20
  }
}
```

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.sprocket --format json`
