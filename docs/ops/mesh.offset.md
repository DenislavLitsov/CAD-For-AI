# mesh.offset

Grow (distance > 0) or shrink (distance < 0) a closed mesh; outward edges become rounds.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | a closed mesh (B-reps are tessellated). |
| `distance_mm` | `float mm` | required | offset distance, positive outward. |
| `voxel_mm` | `float mm >0 \| None` | `null` | grid size; default about 2 million voxels over the grown bounding box. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the offset solid |
| `voxel_mm` | mm | scalar | voxel size used |

## Interpretation

Signed distance on a voxel grid, exact within 3 voxels of the offset surface, then marching cubes and
simplify(voxel/10): the surface lies within voxel/2 of the true offset (sharp inner corners are cut).
Offset faces keep the name of the face they came from; the rounds an outward offset creates are
<feature>.round.

[Diagnostics](../errors.md) include `E_TOO_LARGE`, `E_GEOM_EMPTY`.

## Example 1

The ideal rounded cube has volume 1000 + 600 + 30 pi + 4 pi / 3 mm3. Allow about 1 percent.

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.offset --json -` send just `params` on stdin.

```json
{
  "op": "mesh.offset",
  "params": {
    "distance_mm": 1,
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
    "volume_mm3": 1696.24,
    "voxel_mm": 0.25
  },
  "method": "voxel",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "mesh.offset@1.0.0",
  "summary": "volume_mm3 1696.24, voxel_mm 0.25"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 1698.43657 | 17 |
| `voxel_mm` | 0.25 | 1e-08 |

## Verification

- [`tests/ops/mesh/test_offset.py::test_cube_offset_matches_steiner_formula`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_offset.py)
- [`tests/ops/mesh/test_offset.py::test_inward_offset_and_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_offset.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.offset --format json`
