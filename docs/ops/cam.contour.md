# cam.contour

Contour toolpath along the outline of a part, offset by the tool radius.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `toolpath`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `tool` | `ProfileRef` | required | tool profile (tool:<id>: d_mm, type). |
| `depth_mm` | `float mm >0` | required | cutting depth from the top. |
| `side` | `outside\|inside` | `"outside"` | outside cuts around the part, inside along its inner outline. |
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
| `path_length_mm` | mm | scalar | length of the tool-centre path |
| `uncut_area_mm2` | mm2 | scalar | area beside the outline that the cutter does not reach |

## Interpretation

Offsets the projected outer boundary. Inside cuts the inward offset of that outline. Internal holes are separate features. path_length_mm excludes approaches.
uncut_area_mm2 counts rounded inner corners and all slots and gaps too narrow for the cutter. Only such places are a warning.
Starts at the work origin and retracts along Z. Unspecified feeds are illustrative. With no spindle speed the path is a preview and produces W_ESTIMATE. Verify setup and entry conditions separately.

[Diagnostics](../errors.md) include `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_KERNEL_MISMATCH`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_PROFILE_INVALID`, `W_ESTIMATE`, `CAM_UNCUT`.

## Example 1

outside a 50 x 30 rectangle the centre path of a d6 tool is 2 (50 + 30) + 2 pi 3

Pass this object to the MCP tool `cad_call`. For `cadforai cam.contour --json -` send just `params` on stdin.

```json
{
  "op": "cam.contour",
  "params": {
    "depth_mm": 10,
    "model": "fixture:box:x_mm=50,y_mm=30,z_mm=10",
    "side": "outside",
    "tool": "tool:endmill_6"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1.4118571271426461e-05
  },
  "checks": {
    "cols": [
      "id",
      "status",
      "value",
      "limit",
      "margin"
    ],
    "rows": [
      [
        "cam.uncut_area_mm2",
        "pass",
        0,
        0,
        0
      ]
    ]
  },
  "data": {
    "cut_length_mm": 193.85,
    "levels": 1,
    "moves": 1032,
    "path_length_mm": 178.85,
    "preview": true,
    "rapid_length_mm": 61.765,
    "safe_z_mm": 15,
    "time_s": 22.38,
    "uncut_area_mm2": 0
  },
  "method": "toolpath",
  "models": {
    "out": "box-contour@v1"
  },
  "ok": true,
  "op": "cam.contour@1.0.0",
  "summary": "WARN path 178.85 mm, uncut 0 mm2 (estimate)",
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
| `path_length_mm` | 178.84955592153875 | 0.00017884955592153875 |

## Verification

- [`tests/ops/cam/test_mill.py::test_contour`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_mill.py)
- [`tests/ops/cam/test_mill.py::test_a_slot_narrower_than_the_cutter_is_reported`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_mill.py)
- [`tests/ops/cam/test_mill.py::test_bad_tool`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_mill.py)

[Related operations](../capabilities.md#cam) · [Agent guide](../agent-guide.md) · `cadforai describe cam.contour --format json`
