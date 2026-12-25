# cam.pocket

Pocket toolpath clearing the region of one face down to a depth.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `toolpath`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `face` | `OneFace` | required | the face whose outline bounds the pocket (its region is cleared). |
| `tool` | `ProfileRef` | required | tool profile (tool:<id>: d_mm, type). |
| `stepover_mm` | `float mm >0` | required | distance between neighbouring passes. |
| `depth_mm` | `float mm >0` | required | pocket depth below the face. |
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
| `coverage_ratio` | ratio | scalar | fraction of the target region swept |
| `removed_mm3` | mm3 | scalar | material volume the pocket toolpath removes |
| `min_wall_distance_mm` | mm | scalar | smallest distance from a tool centre to the pocket wall |
| `uncut_area_mm2` | mm2 | scalar | area of the target region that the cutter does not reach |

## Interpretation

Clears one horizontal top face with parallel passes and an offset finish. Measures the intersection of stock with swept cutter volume. Inside corners keep the tool radius.
uncut_area_mm2 counts those corners and all places too narrow for the cutter. Only such places are a warning.
Starts at the work origin and retracts along Z. Unspecified feeds are illustrative. With no spindle speed the path is a preview and produces W_ESTIMATE. Verify setup and entry conditions separately.

[Diagnostics](../errors.md) include `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_KERNEL_MISMATCH`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_PROFILE_INVALID`, `W_ESTIMATE`, `CAM_UNCUT`.

## Example 1

a 20 x 20 x 5 pocket cut with a d6 tool leaves r3 corners: (400 - 4 x 9 (1 - pi/4)) x 5

Pass this object to the MCP tool `cad_call`. For `cadforai cam.pocket --json -` send just `params` on stdin.

```json
{
  "op": "cam.pocket",
  "params": {
    "depth_mm": 5,
    "face": "box.top",
    "model": "fixture:box:x_mm=20,y_mm=20,z_mm=5",
    "stepover_mm": 2.5,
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
        7.726,
        7.726,
        0
      ]
    ]
  },
  "data": {
    "coverage_ratio": 0.9807,
    "cut_length_mm": 210,
    "levels": 1,
    "min_wall_distance_mm": 3,
    "moves": 32,
    "preview": true,
    "rapid_length_mm": 101.945,
    "removed_mm3": 1961.37,
    "safe_z_mm": 10,
    "time_s": 35,
    "uncut_area_mm2": 7.726
  },
  "method": "toolpath",
  "models": {
    "out": "box-pocket@v1"
  },
  "ok": true,
  "op": "cam.pocket@1.0.0",
  "summary": "WARN removed 1961.37 mm3, uncut 7.726 mm2 (estimate)",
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
| `min_wall_distance_mm` | 3.0 | 3.0000000000000004e-09 |
| `removed_mm3` | 1961.3716694115408 | 0.001961371669411541 |

## Verification

- [`tests/ops/cam/test_mill.py::test_pocket`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_mill.py)
- [`tests/ops/cam/test_mill.py::test_a_comb_and_the_gap_between_two_bodies_are_reported`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_mill.py)
- [`tests/ops/cam/test_mill.py::test_bad_tool`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_mill.py)

[Related operations](../capabilities.md#cam) · [Agent guide](../agent-guide.md) · `cadforai describe cam.pocket --format json`
