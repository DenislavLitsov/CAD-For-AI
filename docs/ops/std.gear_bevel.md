# std.gear_bevel

Make one bevel gear for a specified shaft angle and mating gear.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `module_mm` | `float mm >0` | required | module at the large end. |
| `teeth` | `int` | required | tooth count of this gear. |
| `mate_teeth` | `int` | required | tooth count of its mate. |
| `shaft_angle_deg` | `float deg` | `90` | included angle of the two axes. |
| `width_mm` | `float mm >0` | `10` | face width measured along the pitch cone. |
| `bore_mm` | `float mm >=0` | `0` | optional cylindrical through bore. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `pitch_d_mm` | mm | scalar | pitch diameter at the large end |
| `pitch_angle_deg` | deg | scalar | pitch cone half-angle |
| `mate_angle_deg` | deg | scalar | pitch cone half-angle of mate |
| `cone_distance_mm` | mm | scalar | slant distance to the pitch apex |
| `small_pitch_d_mm` | mm | scalar | pitch diameter at the small end |
| `axial_width_mm` | mm | scalar | face width projected along the shaft |
| `root_d_mm` | mm | scalar | large-end root diameter |
| `tip_d_mm` | mm | scalar | large-end tip diameter |
| `volume_mm3` | mm3 | scalar | finished gear volume |

## Interpretation

Straight teeth from a 20-degree virtual spur profile on the back cone, with flat end trims.
Use the paired cone angles and common cone distance for layout. Check fit before cutting.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`.

## Example 1

at right angles the pitch cone angle is atan(20/40), diameter = 2 x 20 mm

Pass this object to the MCP tool `cad_call`. For `cadforai std.gear_bevel --json -` send just `params` on stdin.

```json
{
  "op": "std.gear_bevel",
  "params": {
    "mate_teeth": 40,
    "module_mm": 2,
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
    "axial_width_mm": 8.944,
    "cone_distance_mm": 44.721,
    "mate_angle_deg": 63.43,
    "pitch_angle_deg": 26.57,
    "pitch_d_mm": 40,
    "root_d_mm": 35.528,
    "small_pitch_d_mm": 31.056,
    "tip_d_mm": 43.578,
    "volume_mm3": 8725.91
  },
  "method": "back_cone",
  "models": {
    "out": "gear_bevel1@v1"
  },
  "ok": true,
  "op": "std.gear_bevel@1.0.0",
  "summary": "pitch_d_mm 40, pitch_angle_deg 26.57, mate_angle_deg 63.43"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `pitch_angle_deg` | 26.565051177 | 2.6565051177e-05 |
| `pitch_d_mm` | 40 | 3.9999999999999996e-05 |

## Verification

- [`tests/ops/std/test_transmission.py::test_bevel`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_transmission.py)
- [`tests/ops/std/test_transmission.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_transmission.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.gear_bevel --format json`
