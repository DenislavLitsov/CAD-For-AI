# mesh.hollow

Hollow a closed mesh to a uniform wall; the outside stays exact, open faces open up.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | a closed mesh (B-reps are tessellated). |
| `wall_mm` | `float mm >0` | required | wall thickness, measured from the faces that stay closed. |
| `voxel_mm` | `float mm >0 \| None` | `null` | grid size of the cavity; default about 2 million voxels over the bounding box. |
| `open_faces` | `FaceSel \| None` | `null` | faces to remove (the cavity runs through them), e.g. "box.top". |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the hollowed solid |
| `cavity_mm3` | mm3 | scalar | volume removed (model minus result) |
| `voxel_mm` | mm | scalar | voxel size used |

## Interpretation

The cavity is the set of points at least wall_mm from the kept faces, meshed by marching cubes (within
voxel/2) and cut from the model with an exact boolean, so the outer faces keep their names and the cavity
faces are <feature>.inner. An enclosed cavity needs a drain hole for resin or powder processes.

[Diagnostics](../errors.md) include `E_TOO_LARGE`, `E_GEOM_EMPTY`.

## Example 1

Compare with spheres of radii 10 and 8 mm. Allow 65 mm3 for mesh and voxel approximation.

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.hollow --json -` send just `params` on stdin.

```json
{
  "op": "mesh.hollow",
  "params": {
    "model": "fixture:sphere",
    "voxel_mm": 0.5,
    "wall_mm": 2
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
    "cavity_mm3": 2129.72,
    "volume_mm3": 2045.8,
    "voxel_mm": 0.5
  },
  "method": "voxel",
  "models": {
    "out": "sphere@v1"
  },
  "ok": true,
  "op": "mesh.hollow@1.0.0",
  "summary": "volume_mm3 2045.8, cavity_mm3 2129.72, voxel_mm 0.5"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `cavity_mm3` | 2144.66 | 65 |
| `volume_mm3` | 2044.13 | 65 |
| `voxel_mm` | 0.5 | 1e-08 |

## Verification

- [`tests/ops/mesh/test_hollow.py::test_sphere_cavity`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_hollow.py)
- [`tests/ops/mesh/test_hollow.py::test_open_top_box`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_hollow.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.hollow --format json`
