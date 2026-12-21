# std.pulley

Make a synchronous belt pulley with a round bore.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `profile` | `str` | `"GT2"` | belt profile and pitch designation. |
| `teeth` | `int` | `20` | number of teeth. |
| `width_mm` | `float mm >0` | `6` | belt face width. |
| `bore_mm` | `float mm >=0` | `5` | shaft bore diameter, zero for a solid hub. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `pitch_d_mm` | mm | scalar | diameter of the belt pitch circle |
| `pitch_mm` | mm | scalar | belt tooth spacing |
| `outside_d_mm` | mm | scalar | pulley land diameter |
| `root_d_mm` | mm | scalar | groove bottom diameter |
| `profile_name` | str | scalar | normalized belt profile |
| `source` | str | scalar | pitch and depth reference |
| `volume_mm3` | mm3 | scalar | pulley volume |

## Interpretation

GT2 means 2GT. Also accepts 3GT. Pitch, outside and root dimensions follow the cited table.
The smooth grooves approximate tooth space for layout. Check the supplier profile before production.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_SCHEMA_INVALID`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`.

## Example 1

20 pitches of 2 mm give circumference 40 mm and diameter 40 / pi mm

Pass this object to the MCP tool `cad_call`. For `cadforai std.pulley --json -` send just `params` on stdin.

```json
{
  "op": "std.pulley",
  "params": {
    "profile": "GT2",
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
    "outside_d_mm": 12.224,
    "pitch_d_mm": 12.732,
    "pitch_mm": 2,
    "profile_name": "2GT",
    "root_d_mm": 10.724,
    "source": "EDPT 2GT pulley dimension table",
    "volume_mm3": 526.89
  },
  "method": "pulley_envelope",
  "models": {
    "out": "pulley1@v1"
  },
  "ok": true,
  "op": "std.pulley@1.0.0",
  "summary": "pitch_d_mm 12.732, pitch_mm 2, outside_d_mm 12.224"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `pitch_d_mm` | 12.7323954474 | 1.2732395447399999e-05 |

## Verification

- [`tests/ops/std/test_transmission.py::test_timing_pulley`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_transmission.py)
- [`tests/ops/std/test_transmission.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_transmission.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.pulley --format json`
