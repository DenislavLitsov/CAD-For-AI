# cam.read

Read CNC G-code into a toolpath with lengths and machining time.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `toolpath`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path` | `FileIn` | required | the G-code file. |
| `dialect` | `auto\|grbl\|linuxcnc\|fanuc` | `"auto"` | the controller dialect; auto detects it. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `dialect` | str | scalar | requested or detected NC dialect, generic if unidentified |
| `moves` | count | scalar | motion blocks |
| `cut_length_mm` | mm | scalar | length of the cutting moves |
| `rapid_length_mm` | mm | scalar | length of the rapid moves |
| `time_s` | s | scalar | time at the programmed feeds (rapids excluded) |

## Interpretation

Reads local UTF-8 NC files with linear and XY arc moves, G20/G21, G90/G91 and units per minute. Time excludes rapid moves. Unknown motion codes and cycles produce line errors.

[Diagnostics](../errors.md) include `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_KERNEL_MISMATCH`, `E_REF_NOT_FOUND`, `E_PATH_OUTSIDE`, `E_GCODE_PARSE`, `W_ESTIMATE`.

## Example 1

G1 X10 Y0 F600 then G1 X10 Y10 from the origin: 20 mm at 600 mm/min = 10 mm/s takes 2.0 s

Save G21, G90, G1 X10 Y0 F600 and G1 X10 Y10 as successive lines in cam_read_square.nc.

Pass this object to the MCP tool `cad_call`. For `cadforai cam.read --json -` send just `params` on stdin.

```json
{
  "op": "cam.read",
  "params": {
    "dialect": "auto",
    "path": "cam_read_square.nc"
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
    "cut_length_mm": 20,
    "dialect": "generic",
    "moves": 2,
    "rapid_length_mm": 0,
    "time_s": 2
  },
  "method": "toolpath",
  "models": {
    "out": "read1@v1"
  },
  "ok": true,
  "op": "cam.read@1.0.0",
  "summary": "moves 2, cut_length_mm 20, rapid_length_mm 0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `moves` | 2 | 0.0 |
| `cut_length_mm` | 20.0 | 2e-08 |
| `rapid_length_mm` | 0.0 | 1e-09 |
| `time_s` | 2.0 | 2e-09 |

## Verification

- [`tests/ops/cam/test_nc.py::test_read`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_nc.py)
- [`tests/ops/cam/test_nc.py::test_unsupported`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_nc.py)

[Related operations](../capabilities.md#cam) · [Agent guide](../agent-guide.md) · `cadforai describe cam.read --format json`
