# gcode.voxelize

Voxels of the printed beads: occupancy, bead direction and layer per voxel.

**Stable** · version 1.0.0

Accepted model kinds include toolpath.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `toolpath` | `ToolpathIn` | required | the printed toolpath (or a .gcode path). |
| `voxel_mm` | `float mm >0` | `0.1` | voxel edge. |
| `region` | `EntitySel \| None` | `null` | crop to entities of a model (part::all): its frame, its solid as the base. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `filled_ratio` | ratio | scalar | occupied voxels / voxels of the region's solid (else of the outlines) |
| `voxels` | count | scalar | occupied voxels |

## Interpretation

Beads: stadium sections (w from volume) along their centre lines. files.voxels (npz): occ, dir_bin
(12 x 15 deg, 255 empty), z_layer, origin_mm, voxel_mm, frame. No region: the recorded model frame,
filled_ratio against each slice's outline.

[Diagnostics](../errors.md) include `E_TOO_LARGE`, `E_TWIN_REGISTRATION`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_PARAM_TYPE`, `E_PARAM_RANGE`.

## Example 1

2 layers of a solid 20 x 20 mm box at 0.1 mm: about 20 x 20 x 0.4 / 0.001 voxels

Pass this object to the MCP tool `cad_call`. For `cadforai gcode.voxelize --json -` send just `params` on stdin.

```json
{
  "op": "gcode.voxelize",
  "params": {
    "toolpath": "fixture:gcode_box:z_mm=0.4",
    "voxel_mm": 0.1
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.05,
    "voxel_mm": 0.1
  },
  "data": {
    "filled_ratio": 0.9975,
    "voxels": 159592
  },
  "files": {
    "voxels": ".cadforai/out/r-<id>-voxels.npz"
  },
  "method": "voxel",
  "ok": true,
  "op": "gcode.voxelize@1.0.0",
  "summary": "159592 voxels of 0.1 mm (159.6 mm3 of 162.1 extruded), filled 0.998; grid 201 x 201 x 4 in the model frame"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `voxels` | 160000 | 4000 |

## Verification

- [`tests/ops/gcode/test_voxelize.py::test_bead_volume_is_conserved`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_voxelize.py)
- [`tests/ops/gcode/test_voxelize.py::test_hollow_neck_filled_ratio_in_the_model`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_voxelize.py)
- [`tests/ops/gcode/test_voxelize.py::test_direction_bins_and_layers`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_voxelize.py)
- [`tests/ops/gcode/test_voxelize.py::test_voxel_file_round_trip`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_voxelize.py)
- [`tests/ops/gcode/test_voxelize.py::test_coarse_voxels_of_a_solid_neck_are_solid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_voxelize.py)
- [`tests/ops/gcode/test_voxelize.py::test_too_many_voxels_suggest_a_size`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_voxelize.py)

[Related operations](../capabilities.md#gcode) · [Agent guide](../agent-guide.md) · `cadforai describe gcode.voxelize --format json`
