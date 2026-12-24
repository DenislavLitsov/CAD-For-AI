# gcode.thermal_history

Layer times and reheating of a printed toolpath.

**Stable** · version 1.0.0

Accepted model kinds include toolpath.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `toolpath` | `ToolpathIn` | required | the printed toolpath (gcode.read, slice.run or a .gcode path). |
| `voxel_mm` | `float mm >0` | `0.5` | voxel edge of the heat model. |
| `nozzle_degc` | `float degc` | `210` | assumed bead deposition temperature. |
| `glass_degc` | `float degc` | `60` | glass-transition threshold for reheat counts. |
| `ambient_degc` | `float degc` | `25` | surrounding air temperature. |
| `cooling_s` | `float s` | `8` | exponential cooling time constant. |
| `diffusion_s` | `float s` | `10` | conduction time scale over 1 mm. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `layer_time_min_s` | s | scalar | shortest layer time (first to last move of a layer) |
| `layer_time_max_s` | s | scalar | longest layer time |
| `reheat_count` | count | scalar | voxels heated again above the glass transition after cooling |
| `voxels` | count | scalar | occupied voxels in the thermal calculation |
| `cooled_count` | count | scalar | voxels crossing below glass before the last move |
| `layers` | table | table | layer, start time, duration, deposited voxels and new reheats |
| `assumptions` | factor | map | grid, temperatures, time constants and model frame |

## Interpretation

Screening model with midpoint layer deposition, vertical conduction and ambient convection.
Uses feed time and the supplied constants. Ignores fan changes, in-plane conduction and heated bed.
A reheat is a distinct occupied voxel crossing back above glass after cooling. Check resolution.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`, `E_KERNEL_MISMATCH`.

## Example 1

one 20 mm square perimeter per layer at 20 mm/s: 4 x 20 mm / 20 mm/s = 4.0 s (z moves within 1 %)

Pass this object to the MCP tool `cad_call`. For `cadforai gcode.thermal_history --json -` send just `params` on stdin.

```json
{
  "op": "gcode.thermal_history",
  "params": {
    "toolpath": "fixture:gcode_square_loop:side_mm=20,feed_mm_s=20",
    "voxel_mm": 0.5
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "voxel_mm": 0.5
  },
  "data": {
    "assumptions": {
      "ambient_degc": 25,
      "cooling_s": 8,
      "diffusion_s": 10,
      "frame": "plate",
      "glass_degc": 60,
      "heat_flow": "vertical",
      "nozzle_degc": 210,
      "voxel_mm": 0.5
    },
    "cooled_count": 0,
    "layer_time_max_s": 4.963,
    "layer_time_min_s": 4.02,
    "layers": {
      "cols": [
        "layer",
        "start_s",
        "time_s",
        "deposited_voxels",
        "new_reheats"
      ],
      "rows": [
        [
          0,
          0,
          4.963,
          160,
          0
        ],
        [
          1,
          4.963,
          4.02,
          160,
          0
        ],
        [
          2,
          8.983,
          4.02,
          320,
          0
        ],
        [
          3,
          13,
          4.02,
          160,
          0
        ],
        [
          4,
          17.02,
          4.02,
          160,
          0
        ]
      ]
    },
    "reheat_count": 0,
    "voxels": 320
  },
  "files": {
    "thermal": ".cadforai/out/r-<id>-thermal.npz"
  },
  "method": "transient_voxel",
  "ok": true,
  "op": "gcode.thermal_history@1.0.0",
  "summary": "layer_time_min_s 4.02, layer_time_max_s 4.963, reheat_count 0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `layer_time_min_s` | 4.0 | 0.04 |

## Verification

- [`tests/ops/gcode/test_thermal.py::test_layer_time`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_thermal.py)
- [`tests/ops/gcode/test_thermal.py::test_reheat`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_thermal.py)
- [`tests/ops/gcode/test_thermal.py::test_conduction`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_thermal.py)

[Related operations](../capabilities.md#gcode) · [Agent guide](../agent-guide.md) · `cadforai describe gcode.thermal_history --format json`
