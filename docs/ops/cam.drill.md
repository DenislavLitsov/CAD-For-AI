# cam.drill

Drilling cycles for holes, one per hole; through holes drilled past the exit by the tip.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `toolpath`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `holes` | `FaceSel` | required | the hole walls to drill. |
| `tool` | `ProfileRef` | required | drill profile (tool:<id>: d_mm, tip_angle_deg). |
| `feed_mm_s` | `float mm_s \| None` | `null` | cutting feed. Default preview 10 mm/s for milling or 1 mm/s for drilling. |
| `spindle_rpm` | `float rpm \| None` | `null` | clockwise speed. None omits the spindle start. |
| `clearance_mm` | `float mm >0` | `5.0` | transfer height above the stock top. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `moves` | count | scalar | motion blocks |
| `cut_length_mm` | mm | scalar | programmed feed path including plunges |
| `rapid_length_mm` | mm | scalar | rapid travel distance |
| `time_s` | s | scalar | time for feed moves only |
| `preview` | bool | scalar | some feed or spindle settings are unspecified |
| `safe_z_mm` | mm | scalar | rapid transfer height |
| `holes` | table | table | drill centres, tip depths, through status and references |
| `tip_mm` | mm | scalar | conical point length |
| `cycles` | count | scalar | drilling cycles |
| `depth_mm` | mm | scalar | drill depth to the tip, through holes include the tip length |

## Interpretation

Vertical bores open at the top. Through holes include the drill tip beyond the exit. Blind holes stop the tip at the end of the selected cylinder.
Starts at the work origin and retracts along Z. Unspecified feeds are illustrative. With no spindle speed the path is a preview and produces W_ESTIMATE. Verify setup and entry conditions separately.

[Diagnostics](../errors.md) include `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_KERNEL_MISMATCH`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_PROFILE_INVALID`, `W_ESTIMATE`.

## Example 1

4 x d5 through a 10 mm plate with a 118 deg drill: 10 + (d/2) / tan(59 deg)

Pass this object to the MCP tool `cad_call`. For `cadforai cam.drill --json -` send just `params` on stdin.

```json
{
  "op": "cam.drill",
  "params": {
    "holes": "faces(type=cyl)",
    "model": "fixture:drill_plate:n=4,d_mm=5,t_mm=10",
    "tool": "tool:drill_5"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
  },
  "data": {
    "cut_length_mm": 66.009,
    "cycles": 4,
    "depth_mm": 11.502,
    "holes": {
      "cols": [
        "x_mm",
        "y_mm",
        "depth_mm",
        "through",
        "ref"
      ],
      "rows": [
        [
          -30,
          0,
          11.502,
          true,
          "hole.wall[0]"
        ],
        [
          -10,
          0,
          11.502,
          true,
          "hole.wall[1]"
        ],
        [
          10,
          0,
          11.502,
          true,
          "hole.wall[2]"
        ],
        [
          30,
          0,
          11.502,
          true,
          "hole.wall[3]"
        ]
      ]
    },
    "moves": 13,
    "preview": true,
    "rapid_length_mm": 171.009,
    "safe_z_mm": 15,
    "time_s": 66.01,
    "tip_mm": 1.502
  },
  "method": "toolpath",
  "models": {
    "out": "drill_plate-drill@v1"
  },
  "ok": true,
  "op": "cam.drill@1.0.0",
  "summary": "WARN cycles 4, depth_mm 11.502, tip_mm 1.502 (estimate)",
  "verdict": "warn",
  "warn": [
    {
      "code": "W_ESTIMATE",
      "msg": "Preview settings. Verify feed, plunge, spindle speed, origin and clearances for the machine."
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `cycles` | 4 | 0.0 |
| `depth_mm` | 11.5021515475689 | 1.15021515475689e-05 |

## Verification

- [`tests/ops/cam/test_mill.py::test_drill`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_mill.py)
- [`tests/ops/cam/test_mill.py::test_bad_tool`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_mill.py)

[Related operations](../capabilities.md#cam) · [Agent guide](../agent-guide.md) · `cadforai describe cam.drill --format json`
