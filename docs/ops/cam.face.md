# cam.face

Facing toolpath over the top face of a part: parallel passes at a stepover.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `toolpath`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part or stock whose top face is faced. |
| `tool` | `ProfileRef` | required | tool profile (tool:<id>: d_mm, type). |
| `stepover_mm` | `float mm >0` | required | distance between neighbouring passes (at most the tool diameter). |
| `depth_mm` | `float mm >0` | required | material removed from the top. |
| `feed_mm_s` | `float mm_s \| None` | `null` | cutting feed. Default preview 10 mm/s for milling or 1 mm/s for drilling. |
| `plunge_mm_s` | `float mm_s \| None` | `null` | axial entry rate. Defaults to one third of the feed. |
| `spindle_rpm` | `float rpm \| None` | `null` | clockwise speed. None omits the spindle start. |
| `clearance_mm` | `float mm >0` | `5.0` | transfer height above the stock top. |
| `stepdown_mm` | `float mm >0 \| None` | `null` | maximum depth per level. Defaults to the full cut depth. |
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
| `levels` | count | scalar | depth levels |
| `passes` | count | scalar | facing passes across the top face |
| `coverage_ratio` | ratio | scalar | fraction of the top face the tool sweeps |

## Interpretation

Faces the top XY planes along X. Check coverage_ratio. The count includes all depth levels.
Starts at the work origin and retracts along Z. Unspecified feeds are illustrative. With no spindle speed the path is a preview and produces W_ESTIMATE. Verify setup and entry conditions separately.

[Diagnostics](../errors.md) include `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_KERNEL_MISMATCH`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_PROFILE_INVALID`, `W_ESTIMATE`.

## Example 1

a 50 mm wide face at a 5 mm stepover takes 50 / 5 = 10 passes; a d6 tool covers it fully

Pass this object to the MCP tool `cad_call`. For `cadforai cam.face --json -` send just `params` on stdin.

```json
{
  "op": "cam.face",
  "params": {
    "depth_mm": 0.5,
    "model": "fixture:box:x_mm=50,y_mm=50,z_mm=10",
    "stepover_mm": 5,
    "tool": "tool:endmill_6"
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
    "coverage_ratio": 1,
    "cut_length_mm": 615,
    "levels": 1,
    "moves": 41,
    "passes": 10,
    "preview": true,
    "rapid_length_mm": 150.92,
    "safe_z_mm": 15,
    "time_s": 72.5
  },
  "method": "toolpath",
  "models": {
    "out": "box-face@v1"
  },
  "ok": true,
  "op": "cam.face@1.0.0",
  "summary": "WARN passes 10, coverage_ratio 1, levels 1 (estimate)",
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
| `passes` | 10 | 0.0 |
| `coverage_ratio` | 1.0 | 1e-09 |

## Verification

- [`tests/ops/cam/test_mill.py::test_face`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_mill.py)
- [`tests/ops/cam/test_mill.py::test_bad_tool`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_mill.py)

[Related operations](../capabilities.md#cam) · [Agent guide](../agent-guide.md) · `cadforai describe cam.face --format json`
