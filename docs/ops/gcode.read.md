# gcode.read

Read FDM G-code into a toolpath model: moves, volumes, widths, layers.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `toolpath`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path` | `FileIn \| None` | `null` | the G-code file (.gcode, .gco; plain text). |
| `flavor` | `auto\|marlin\|klipper\|reprap` | `"auto"` | how G90/G91 treat E (auto: from the file). |
| `plate_transform` | `list[list[float]] \| None` | `null` | 4x4 model -> plate transform used to slice (turns about z only). |
| `content` | `str \| None` | `null` | inline G-code instead of a file (literal \n splits lines). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

Choose at most one of `path`, `content`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `layers` | count | scalar | printed layers (layers with extrusions) |
| `moves` | count | scalar | moves read (an arc counts once per chord) |
| `extruded_mm3` | mm3 | scalar | extruded volume after every flow multiplier (M221, filament area) |
| `time_s` | s | scalar | print time: the slicer's estimate in the file, else the feed-rate time |
| `slicer` | str | scalar | slicer named in the file (empty when none) |
| `slicer_version` | str | scalar | its version |
| `bounds_min_mm` | mm | vec3 | min corner of the object's beads (edges, plate frame) |
| `bounds_max_mm` | mm | vec3 | max corner of the object's beads (edges, plate frame) |

## Interpretation

width_mm from volume: w = A/h + h(1 - pi/4). Saved as <stem>-toolpath; a .gcode path is a toolpath too.

[Diagnostics](../errors.md) include `E_GCODE_PARSE`, `E_REF_NOT_FOUND`, `E_GEOM_EMPTY`, `E_PARAM_MISSING`, `E_PARAM_TYPE`, `E_PARAM_RANGE`.

## Example 1

0.8 mm of 1.75 mm filament: 0.8 pi 0.875^2 = 1.924226 mm3 on one layer

Pass this object to the MCP tool `cad_call`. For `cadforai gcode.read --json -` send just `params` on stdin.

```json
{
  "op": "gcode.read",
  "params": {
    "content": "; filament_diameter = 1.75\nM83\n;LAYER_CHANGE\nG1 Z0.2\n;TYPE:Outer wall\nG1 X10 E0.4 F1200\nG1 Y10 E0.4\n"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.01,
    "rel": 1e-06
  },
  "data": {
    "bounds_max_mm": [
      10.262,
      10.262,
      0.2
    ],
    "bounds_min_mm": [
      -0.262,
      -0.262,
      0
    ],
    "extruded_mm3": 1.924,
    "layers": 1,
    "moves": 3,
    "slicer": "",
    "slicer_version": "",
    "time_s": 1
  },
  "method": "toolpath",
  "models": {
    "out": "read1@v1"
  },
  "ok": true,
  "op": "gcode.read@1.0.0",
  "summary": "1 layer, 3 moves, 1.9 mm3, 0m 01s (unknown slicer); beads 10.52 x 10.52 x 0.20 mm"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `layers` | 1 | 0 |
| `extruded_mm3` | 1.924226 | 1e-06 |

## Verification

- [`tests/ops/gcode/test_read.py::test_widths_from_volume_are_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_read.py)
- [`tests/ops/gcode/test_read.py::test_arc_lengths_exact_within_chord`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_read.py)
- [`tests/ops/gcode/test_read.py::test_m82_and_m83_give_equal_volumes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_read.py)
- [`tests/ops/gcode/test_read.py::test_m221_scales_volumes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_read.py)
- [`tests/ops/gcode/test_read.py::test_recorded_orca_cube_has_100_layers`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_read.py)
- [`tests/ops/gcode/test_read.py::test_plate_transform_and_inline_content`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_read.py)
- [`tests/ops/gcode/test_read.py::test_bounds_are_bead_edges`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_read.py)
- [`tests/ops/gcode/test_read.py::test_names_and_escaped_content`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_read.py)

[Related operations](../capabilities.md#gcode) · [Agent guide](../agent-guide.md) · `cadforai describe gcode.read --format json`
