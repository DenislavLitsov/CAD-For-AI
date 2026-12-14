# gcode.thermal_history

Layer times and reheating of a printed toolpath (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Accepted model kinds include toolpath.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `toolpath` | `ToolpathIn` | required | the printed toolpath (gcode.read, slice.run or a .gcode path). |
| `voxel_mm` | `float mm >0` | `0.5` | voxel edge of the heat model. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `layer_time_min_s` | s | scalar | shortest layer time (first to last move of a layer) |
| `layer_time_max_s` | s | scalar | longest layer time |
| `reheat_count` | count | scalar | voxels heated again above the glass transition after cooling |

## Interpretation

Layer time is the feed-rate time of a layer's moves; reheat_count needs a transient heat model on the
voxels of gcode.voxelize (bead deposition temperature, conduction to the layer below, convection).

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

one 20 mm square perimeter per layer at 20 mm/s: 4 x 20 mm / 20 mm/s = 4.0 s (z moves within 1 %)

```json
{
  "expect": {
    "layer_time_min_s": [
      4.0,
      0.01
    ]
  },
  "params": {
    "toolpath": "fixture:gcode_square_loop:side_mm=20,feed_mm_s=20",
    "voxel_mm": 0.5
  }
}
```

[Related operations](../capabilities.md#gcode) · [Agent guide](../agent-guide.md) · `cadforai describe gcode.thermal_history --format json`
