# mesh.retopology

Rebuild a mesh with even, feature-aligned triangles or quads of about edge_mm.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the mesh to rebuild (B-reps are tessellated). |
| `edge_mm` | `float mm >0` | required | target edge length of the new mesh. |
| `quads` | `bool` | `true` | quad-dominant output (pairs of triangles), else triangles only. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `tris` | count | scalar | triangles of the result |
| `quads` | count | scalar | quads of the result (0 when quads is false) |
| `max_dev_mm` | mm | scalar | largest distance between the input and the result surface |
| `area_mm2` | mm2 | scalar | surface area of the result |

## Interpretation

Protect label boundaries and sharp edges. Project smoothed vertices back to the input.
The saved mesh stays triangulated. files.topology is an OBJ with explicit quad faces when requested.
max_dev_mm samples both directions and can miss local peaks. Vertex attributes are dropped.

[Diagnostics](../errors.md) include `E_TOO_LARGE`, `E_GEOM_EMPTY`, `E_MODEL_INVALID`, `E_GEOM_OP_FAILED`, `E_PARAM_RANGE`, `W_ATTRIBUTES_LOST`.

## Example 1

4 pi r^2 = 1256.637 for r 10 (area within 0.5 %); max_dev_mm <= 0.05 at edge 1 mm (0.025 +- 100 %)

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.retopology --json -` send just `params` on stdin.

```json
{
  "op": "mesh.retopology",
  "params": {
    "edge_mm": 1,
    "model": "fixture:sphere:r_mm=10"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.2504640038022137
  },
  "data": {
    "area_mm2": 1252.761,
    "max_dev_mm": 0.03,
    "quads": 1410,
    "tris": 3108
  },
  "files": {
    "topology": ".cadforai/out/r-<id>-topology.obj"
  },
  "method": "isotropic_remesh",
  "models": {
    "out": "sphere@v1"
  },
  "ok": true,
  "op": "mesh.retopology@1.0.0",
  "summary": "tris 3108, quads 1410, max_dev_mm 0.03"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 1256.637 | 6.283185 |
| `max_dev_mm` | 0.025 | 0.025 |

## Verification

- [`tests/ops/mesh/test_retopology.py::test_sphere`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_retopology.py)
- [`tests/ops/mesh/test_retopology.py::test_sharp_boundaries`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_retopology.py)
- [`tests/ops/mesh/test_retopology.py::test_budget`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_retopology.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.retopology --format json`
