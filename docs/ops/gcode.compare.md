# gcode.compare

Compare two slices: time, travel, filament, lost layers, lost plastic and seams.

**Stable** · version 1.0.0

Accepted model kinds include toolpath, mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `a` | `ToolpathIn` | required | earlier toolpath. |
| `b` | `ToolpathIn` | required | new toolpath. |
| `model` | `MeshIn \| None` | `null` | model of b. Tells a part made lower from lost layers and names moved seams' faces. |
| `max_time_delta_pct` | `float pct` | `3` | most extra print time. |
| `max_travel_delta_m` | `float m` | `5` | most extra travel. |
| `max_solid_fill_short_layers` | `int` | `0` | most unchanged layers with less plastic. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `time_a_s` | s | scalar | print time of a |
| `time_b_s` | s | scalar | print time of b |
| `time_delta_pct` | pct | scalar | (b - a) / a print time |
| `travel_delta_m` | m | scalar | travel of b minus travel of a |
| `filament_delta_g` | g | scalar | filament of b minus a (density from the file, else 1.24) |
| `retractions_delta` | count | scalar | retractions of b minus a |
| `layers_a` | count | scalar | layers of a that print the part |
| `layers_b` | count | scalar | layers of b that print the part |
| `layers_compared` | count | scalar | layers of b at heights that a prints too |
| `layers_judged` | count | scalar | unchanged layers of b: their plastic was compared |
| `layers_missing` | count | scalar | layers of a that b lacks or prints without an outer wall |
| `layers_added` | count | scalar | layers of b at heights that a does not print |
| `settings_changed` | str | list | settings of walls and infill that differ (first 12): then less plastic only warns; null: the files name none |
| `solid_fill_short_layers` | count | scalar | unchanged layers where b lays less plastic: solid fill, walls or infill |
| `seams_moved` | count | scalar | seams of b over 1 mm from every seam of a on its layer |
| `features` | table | table | per feature: feature delta_mm3 delta_pct (b - a) |

## Interpretation

Layers pair by height. Walls, solid fill and infill are judged where the outline of the layer and of those
around it is unchanged; at another layer height solid fill alone, per mm. Not every layer of b judged, or other
settings of walls or infill: warn.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_TWIN_REGISTRATION`, `E_PARAM_RANGE`, `GCODE_LAYER_MISSING`, `GCODE_SOLID_FILL_SHORT`, `GCODE_SEAM_MOVED`.

## Example 1

a toolpath compared with itself: every delta is 0

Pass this object to the MCP tool `cad_call`. For `cadforai gcode.compare --json -` send just `params` on stdin.

```json
{
  "op": "gcode.compare",
  "params": {
    "a": "fixture:gcode_box",
    "b": "fixture:gcode_box"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1,
    "rel": 1e-06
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
        "gcode.time_delta_pct",
        "pass",
        0,
        3,
        3
      ],
      [
        "gcode.travel_delta_m",
        "pass",
        0,
        5,
        5
      ],
      [
        "gcode.layers_missing",
        "pass",
        0,
        0,
        0
      ],
      [
        "gcode.solid_fill_short_layers",
        "pass",
        0,
        0,
        0
      ],
      [
        "gcode.layers_judged",
        "pass",
        10,
        10,
        0
      ]
    ]
  },
  "data": {
    "features": {
      "cols": [
        "feature",
        "delta_mm3",
        "delta_pct"
      ],
      "rows": [
        [
          "outer_wall",
          0,
          0
        ],
        [
          "inner_wall",
          0,
          0
        ],
        [
          "solid_infill",
          0,
          0
        ],
        [
          "skirt",
          0,
          0
        ]
      ]
    },
    "filament_delta_g": 0,
    "layers_a": 10,
    "layers_added": 0,
    "layers_b": 10,
    "layers_compared": 10,
    "layers_judged": 10,
    "layers_missing": 0,
    "retractions_delta": 0,
    "seams_moved": 0,
    "settings_changed": null,
    "solid_fill_short_layers": 0,
    "time_a_s": 339.2,
    "time_b_s": 339.2,
    "time_delta_pct": 0,
    "travel_delta_m": 0
  },
  "files": {
    "per_layer": ".cadforai/out/r-<id>-per_layer.csv"
  },
  "method": "toolpath",
  "ok": true,
  "op": "gcode.compare@1.0.0",
  "summary": "no change",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `travel_delta_m` | 0.0 | 1e-12 |
| `seams_moved` | 0 | 0 |

## Verification

- [`tests/ops/gcode/test_compare.py::test_identical_files_have_all_deltas_zero`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_compare.py)
- [`tests/ops/gcode/test_compare.py::test_seam_jump_pair_fails_the_default_comparison`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_compare.py)
- [`tests/ops/gcode/test_compare.py::test_dropped_solid_fill_is_short_and_counted`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_compare.py)
- [`tests/ops/gcode/test_compare.py::test_model_names_the_faces_of_moved_seams`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_compare.py)
- [`tests/ops/gcode/test_compare.py::test_moved_print_compares_in_the_model_frame`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_compare.py)
- [`tests/ops/gcode/test_compare.py::test_lost_walls_and_infill_fail`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_compare.py)
- [`tests/ops/gcode/test_compare.py::test_infill_that_lies_elsewhere`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_compare.py)
- [`tests/ops/gcode/test_compare.py::test_other_settings_leave_a_doubt`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_compare.py)
- [`tests/ops/gcode/test_compare.py::test_lost_layers_fail`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_compare.py)
- [`tests/ops/gcode/test_compare.py::test_a_part_made_lower_misses_nothing`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_compare.py)
- [`tests/ops/gcode/test_compare.py::test_a_taller_part_lost_no_infill`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_compare.py)
- [`tests/ops/gcode/test_compare.py::test_other_layer_height_is_compared_per_mm`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_compare.py)

[Related operations](../capabilities.md#gcode) · [Agent guide](../agent-guide.md) · `cadforai describe gcode.compare --format json`
