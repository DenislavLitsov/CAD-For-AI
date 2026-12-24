# gcode.stats

Time, travel, retractions, z hops, layers and per-feature volume of a toolpath.

**Stable** · version 1.0.0

Accepted model kinds include toolpath.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `toolpath` | `ToolpathIn` | required | the toolpath (gcode.read output, slice.run's models.toolpath, or a .gcode path). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `time_s` | s | scalar | print time: the slicer's estimate in the file, else the feed-rate time |
| `travel_m` | m | scalar | length of the travel moves |
| `retractions` | count | scalar | retractions (a retract block or a G10 counts once) |
| `z_hops` | count | scalar | non-printing rises followed by a fall before the next extrusion |
| `layers` | count | scalar | printed layers |
| `features` | table | table | per feature: feature extruded_mm3 length_m time_s (feed-rate time) |

## Interpretation

Per-feature times are feed-rate times (length / feed, no acceleration); time_s is the slicer's own
estimate when the file has one.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`.

## Example 1

a 20 x 20 mm box, 2 layers of 2 walls and solid infill

Pass this object to the MCP tool `cad_call`. For `cadforai gcode.stats --json -` send just `params` on stdin.

```json
{
  "op": "gcode.stats",
  "params": {
    "toolpath": "fixture:gcode_box:z_mm=0.4"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-06
  },
  "data": {
    "features": {
      "cols": [
        "feature",
        "extruded_mm3",
        "length_m",
        "time_s"
      ],
      "rows": [
        [
          "solid_infill",
          137.16,
          1.685,
          56.15
        ],
        [
          "outer_wall",
          12.73,
          0.1564,
          5.213
        ],
        [
          "inner_wall",
          12.2,
          0.1499,
          4.996
        ],
        [
          "skirt",
          8.467,
          0.104,
          3.467
        ],
        [
          "travel",
          0,
          0.2262,
          1.545
        ]
      ]
    },
    "layers": 2,
    "retractions": 0,
    "time_s": 71.38,
    "travel_m": 0.2262,
    "z_hops": 0
  },
  "method": "toolpath",
  "ok": true,
  "op": "gcode.stats@1.0.0",
  "summary": "2 layers, 1m 11s, travel 0.23 m, 0 retractions, 0 z hops; mm3 solid_infill 137.2, outer_wall 12.7"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `layers` | 2 | 0 |
| `retractions` | 0 | 0 |

## Verification

- [`tests/ops/gcode/test_stats.py::test_box_stats_are_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_stats.py)
- [`tests/ops/gcode/test_stats.py::test_retractions_and_z_hops`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_stats.py)
- [`tests/ops/gcode/test_stats.py::test_feature_volumes_add_up`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_stats.py)

[Related operations](../capabilities.md#gcode) · [Agent guide](../agent-guide.md) · `cadforai describe gcode.stats --format json`
