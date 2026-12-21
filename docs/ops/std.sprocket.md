# std.sprocket

Make a roller-chain sprocket from a chain designation.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `chain` | `str` | `"08B"` | roller chain size designation. |
| `teeth` | `int` | `20` | number of teeth. |
| `bore_mm` | `float mm >=0` | `0` | optional cylindrical through bore. |
| `width_mm` | `float mm >0 \| None` | `null` | optional width inside the inner link clearance. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `pitch_d_mm` | mm | scalar | diameter through the chain roller centres |
| `pitch_mm` | mm | scalar | chord between neighbouring rollers |
| `roller_d_mm` | mm | scalar | nominal roller diameter |
| `seat_r_mm` | mm | scalar | roller seating radius |
| `outside_d_mm` | mm | scalar | tip circle diameter |
| `root_d_mm` | mm | scalar | tooth root circle diameter |
| `width_mm` | mm | scalar | tooth face width |
| `source` | str | scalar | chain dimension reference |
| `volume_mm3` | mm3 | scalar | sprocket volume |

## Interpretation

Simplex B-series chain. The tooth form uses tangential seat and flank arcs with a tip land.
Default tooth width is 90 percent of the inner link width. Check side clearance and wear separately.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_SCHEMA_INVALID`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`.

## Example 1

ISO 606 08B pitch 12.7 mm is a chord of the pitch circle, d = 12.7 / sin(180 deg / 20)

Pass this object to the MCP tool `cad_call`. For `cadforai std.sprocket --json -` send just `params` on stdin.

```json
{
  "op": "std.sprocket",
  "params": {
    "chain": "08B",
    "teeth": 20
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.01
  },
  "data": {
    "outside_d_mm": 86.47,
    "pitch_d_mm": 81.184,
    "pitch_mm": 12.7,
    "roller_d_mm": 8.51,
    "root_d_mm": 72.589,
    "seat_r_mm": 4.298,
    "source": "Renold transmission chain catalogue",
    "volume_mm3": 33196.76,
    "width_mm": 6.975
  },
  "method": "roller_seat",
  "models": {
    "out": "sprocket1@v1"
  },
  "ok": true,
  "op": "std.sprocket@1.0.0",
  "summary": "pitch_d_mm 81.184, pitch_mm 12.7, roller_d_mm 8.51"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `pitch_d_mm` | 81.184155913 | 8.1184155913e-05 |

## Verification

- [`tests/ops/std/test_transmission.py::test_sprocket`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_transmission.py)
- [`tests/ops/std/test_transmission.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_transmission.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.sprocket --format json`
