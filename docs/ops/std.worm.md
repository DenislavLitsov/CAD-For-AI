# std.worm

Calculate the lead and reduction ratio of a worm and wheel.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `module_mm` | `float mm >0` | required | axial module of the worm. |
| `starts` | `int` | required | number of thread starts. |
| `d_mm` | `float mm >0` | required | worm pitch diameter. |
| `wheel_teeth` | `int` | required | tooth count of the wheel. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `lead_angle_deg` | deg | scalar | lead angle at the pitch cylinder |
| `ratio` | factor | scalar | worm speed divided by wheel speed |
| `lead_mm` | mm | scalar | axial advance per turn of the worm |
| `axial_pitch_mm` | mm | scalar | axial distance between adjacent threads |
| `wheel_pitch_d_mm` | mm | scalar | reference pitch diameter of the wheel |

## Interpretation

Nominal geometry and speed ratio only. Does not determine efficiency, load rating or self-locking.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

one start gives lead 2 pi mm, angle atan(2/20) and reduction 30/1

Pass this object to the MCP tool `cad_call`. For `cadforai std.worm --json -` send just `params` on stdin.

```json
{
  "op": "std.worm",
  "params": {
    "d_mm": 20,
    "module_mm": 2,
    "starts": 1,
    "wheel_teeth": 30
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-12
  },
  "data": {
    "axial_pitch_mm": 6.283,
    "lead_angle_deg": 5.711,
    "lead_mm": 6.283,
    "ratio": 30,
    "wheel_pitch_d_mm": 60
  },
  "method": "analytic",
  "ok": true,
  "op": "std.worm@1.0.0",
  "summary": "lead_angle_deg 5.711, ratio 30, lead_mm 6.283"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `lead_angle_deg` | 5.7105931375 | 5.7105931375e-06 |
| `ratio` | 30 | 0 |
| `lead_mm` | 6.28318530718 | 6.28318530718e-06 |

## Verification

- [`tests/ops/std/test_transmission.py::test_worm`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_transmission.py)
- [`tests/ops/std/test_transmission.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_transmission.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.worm --format json`
