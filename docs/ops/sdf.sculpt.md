# sdf.sculpt

Sculpt an organic solid from signed-distance parts blended like clay, named per part.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `parts` | `list[dict]` | required | ordered {"id", "shape", <unit-suffixed keys>, "op": add\|cut\|keep, "blend_mm"}; shapes and keys in docs: meshes-and-sdf. |
| `voxel_mm` | `float mm >0` | `0.25` | grid size; the surface lies within voxel/2 of the field. |
| `mirror_y` | `bool` | `false` | each part also acts mirrored in y = 0 (bounds_mm too); the field is exactly symmetric. |
| `bounds_mm` | `list[tuple[float, float, float]] \| None` | `null` | [[xmin, ymin, zmin], [xmax, ymax, zmax]]: clip box (needed to add a halfspace). |
| `meshes` | `list[MeshIn] \| None` | `null` | model references for parts with shape="mesh" and a zero-based index. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the sculpted solid |
| `tris` | count | scalar | triangles |
| `bodies` | count | scalar | disconnected bodies |

## Interpretation

blend_mm: fillet size where a part meets the field so far. Faces <feature>.part[<id>]; meta.sdf_program.

[Diagnostics](../errors.md) include `E_TOO_LARGE`, `E_GEOM_EMPTY`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai sdf.sculpt --json -` send just `params` on stdin.

```json
{
  "op": "sdf.sculpt",
  "params": {
    "parts": [
      {
        "center_mm": [
          0,
          0,
          10
        ],
        "id": "ball",
        "r_mm": 10,
        "shape": "sphere"
      }
    ],
    "voxel_mm": 0.5
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.25,
    "voxel_mm": 0.5
  },
  "data": {
    "bodies": 1,
    "tris": 2482,
    "volume_mm3": 4181.96
  },
  "method": "voxel",
  "models": {
    "out": "sculpt1@v1"
  },
  "ok": true,
  "op": "sdf.sculpt@1.0.0",
  "summary": "volume_mm3 4181.96, bodies 1, tris 2482"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `bodies` | 1 | 0 |

## Verification

- [`tests/ops/sdf/test_sculpt.py::test_sphere_volume`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sdf/test_sculpt.py)
- [`tests/ops/sdf/test_sculpt.py::test_blend_cut_keep_and_labels`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sdf/test_sculpt.py)
- [`tests/ops/sdf/test_sculpt.py::test_mirror_y_is_symmetric`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sdf/test_sculpt.py)
- [`tests/ops/sdf/test_sculpt.py::test_mirror_y_cut_on_one_side_cuts_both`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sdf/test_sculpt.py)
- [`tests/ops/sdf/test_sculpt.py::test_part_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sdf/test_sculpt.py)
- [`tests/ops/sdf/test_sculpt.py::test_bounds_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sdf/test_sculpt.py)
- [`tests/ops/sdf/test_mesh_blend.py::test_mesh_sculpt_input`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sdf/test_mesh_blend.py)

[Related operations](../capabilities.md#sdf) · [Agent guide](../agent-guide.md) · `cadforai describe sdf.sculpt --format json`
