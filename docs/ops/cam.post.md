# cam.post

Post-process a CNC toolpath into G-code for a controller.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `toolpath` | `ToolpathIn` | required | the CNC toolpath (process cnc). |
| `controller` | `grbl\|linuxcnc\|fanuc` | required | the G-code dialect. |
| `path` | `FileOut` | required | the G-code file to write (workspace-relative). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `lines` | count | scalar | lines written |
| `bytes` | count | scalar | file size |
| `moves` | count | scalar | motion blocks written |
| `readback_max_error_mm` | mm | scalar | largest end-point difference after reading the file back |

## Interpretation

Returns files.out. The provider reads its file back as cam.read would and reports the largest end-point
difference (readback_max_error_mm). Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

3 cutting moves posted and read back with the cam.read rules: end points within 0.001 mm

```json
{
  "expect": {
    "moves": [
      3,
      0.0
    ],
    "readback_max_error_mm": [
      0.0,
      0.001
    ]
  },
  "params": {
    "controller": "grbl",
    "path": "square_grbl.nc",
    "toolpath": "fixture:cnc_square"
  }
}
```

[Related operations](../capabilities.md#cam) · [Agent guide](../agent-guide.md) · `cadforai describe cam.post --format json`
