# sdf.from_mesh_blend

Turn a closed mesh into a signed distance field and round its edges by blend_mm.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | a closed mesh (B-reps are tessellated). |
| `blend_mm` | `float mm >=0` | required | radius of the soft blend on convex and concave edges (0 = the input within the voxel bound). |
| `voxel_mm` | `float mm >0` | `0.25` | grid size of the field; the surface lies within voxel/2 of the blended field's zero level. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the blended solid |
| `bodies` | count | scalar | disconnected bodies after rounding |
| `voxel_mm` | mm | scalar | sample spacing used at each stage |

## Interpretation

Ball opening and closing can remove walls or bridge gaps below twice the radius.
Use several voxels per radius and compare resolutions. Save the output and pass it in sdf.sculpt meshes.

[Diagnostics](../errors.md) include `E_TOO_LARGE`, `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `W_BODIES_CHANGED`, `W_ATTRIBUTES_LOST`.

## Example 1

no blend reproduces the input within the voxel bound: 10^3 = 1000 +- 1 % at voxel 0.25

Pass this object to the MCP tool `cad_call`. For `cadforai sdf.from_mesh_blend --json -` send just `params` on stdin.

```json
{
  "op": "sdf.from_mesh_blend",
  "params": {
    "blend_mm": 0,
    "model": "fixture:cube",
    "voxel_mm": 0.25
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.125,
    "voxel_mm": 0.25
  },
  "data": {
    "bodies": 1,
    "volume_mm3": 999.07,
    "voxel_mm": 0.25
  },
  "method": "voxel",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "sdf.from_mesh_blend@1.0.0",
  "summary": "volume_mm3 999.07, bodies 1, voxel_mm 0.25"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 1000.0 | 10.0 |

## Verification

- [`tests/ops/sdf/test_mesh_blend.py::test_rounded_box`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sdf/test_mesh_blend.py)
- [`tests/ops/sdf/test_mesh_blend.py::test_reentrant_corner`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sdf/test_mesh_blend.py)
- [`tests/ops/sdf/test_mesh_blend.py::test_mesh_sculpt_input`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sdf/test_mesh_blend.py)

[Related operations](../capabilities.md#sdf) · [Agent guide](../agent-guide.md) · `cadforai describe sdf.from_mesh_blend --format json`
