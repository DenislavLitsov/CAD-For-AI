# cam.read

Read CNC G-code into a toolpath with lengths and machining time.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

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
| `moves` | count | scalar | motion blocks |
| `cut_length_mm` | mm | scalar | length of the cutting moves |
| `rapid_length_mm` | mm | scalar | length of the rapid moves |
| `time_s` | s | scalar | time at the programmed feeds (rapids excluded) |

## Interpretation

Produces a toolpath model (process cnc). Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

G1 X10 Y0 F600 then G1 X10 Y10 from the origin: 20 mm at 600 mm/min = 10 mm/s takes 2.0 s

```json
{
  "expect": {
    "cut_length_mm": [
      20.0,
      1e-09
    ],
    "moves": [
      2,
      0.0
    ],
    "rapid_length_mm": [
      0.0,
      1e-09
    ],
    "time_s": [
      2.0,
      1e-09
    ]
  },
  "params": {
    "dialect": "auto",
    "path": "cam_read_square.nc"
  }
}
```

[Related operations](../capabilities.md#cam) · [Agent guide](../agent-guide.md) · `cadforai describe cam.read --format json`
