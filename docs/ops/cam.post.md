# cam.post

Post-process a CNC toolpath into G-code for a controller.

**Stable** · version 1.0.0

Accepted model kinds include toolpath.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `toolpath` | `ToolpathIn` | required | the CNC toolpath (process cnc). |
| `controller` | `grbl\|linuxcnc\|fanuc` | required | the G-code dialect. |
| `path` | `FileOut` | required | the G-code file to write (workspace-relative). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `cut_length_mm` | mm | scalar | programmed feed path including plunges |
| `time_s` | s | scalar | time for feed moves only |
| `lines` | count | scalar | lines written |
| `bytes` | count | scalar | file size |
| `moves` | count | scalar | motion blocks written |
| `readback_max_error_mm` | mm | scalar | largest end-point difference after reading the file back |

## Interpretation

Returns files.out in the common linear and XY arc subset. Checks readback endpoints, feeds and modes before publishing the single-tool NC file. Review origin, speed, tools and clearances in a simulator.
The path must start at the work origin, so turn and mirror it about the origin only. To shift a job, move the part before making the path or set the origin on the machine.

[Diagnostics](../errors.md) include `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_KERNEL_MISMATCH`, `E_REF_NOT_FOUND`, `E_PATH_OUTSIDE`, `E_GCODE_PARSE`, `W_ESTIMATE`.

## Example 1

3 cutting moves posted and read back with the cam.read rules: end points within 0.001 mm

Pass this object to the MCP tool `cad_call`. For `cadforai cam.post --json -` send just `params` on stdin.

```json
{
  "op": "cam.post",
  "params": {
    "controller": "grbl",
    "path": "square_grbl.nc",
    "toolpath": "fixture:cnc_square"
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
    "bytes": 160,
    "cut_length_mm": 30,
    "lines": 9,
    "moves": 3,
    "readback_max_error_mm": 0,
    "time_s": 3
  },
  "files": {
    "out": "square_grbl.nc"
  },
  "method": "toolpath",
  "ok": true,
  "op": "cam.post@1.0.0",
  "summary": "lines 9, moves 3, bytes 160"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `moves` | 3 | 0.0 |
| `readback_max_error_mm` | 0.0 | 0.001 |

## Verification

- [`tests/ops/cam/test_nc.py::test_post`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_nc.py)
- [`tests/ops/cam/test_nc.py::test_unsupported`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_nc.py)

[Related operations](../capabilities.md#cam) · [Agent guide](../agent-guide.md) · `cadforai describe cam.post --format json`
