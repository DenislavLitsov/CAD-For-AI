# mesh.remesh

Split a mesh's edges until none is longer than edge_mm (shape, labels and channels kept).

**Beta** · version 0.9.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the mesh (B-reps are tessellated). |
| `edge_mm` | `float mm >0` | required | longest edge allowed. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `tris` | count | scalar | triangles of the result |
| `max_edge_mm` | mm | scalar | longest edge of the result |

## Interpretation

Beta: edges are only split (Manifold.refine_to_length, repeated at a shrinking length until triangle
diagonals fit too); short edges are not merged and triangle shapes are not equalised (no edge flips or
relaxation), so this is a refinement, not an isotropic remesh. The geometry does not move. More than
settings.max_tris triangles (estimated first) is E_TOO_LARGE with the smallest edge_mm that fits.

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_TOO_LARGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.remesh --json -` send just `params` on stdin.

```json
{
  "op": "mesh.remesh",
  "params": {
    "edge_mm": 2,
    "model": "fixture:cube"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-09
  },
  "data": {
    "max_edge_mm": 1.873,
    "tris": 1440
  },
  "method": "exact_mesh",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "mesh.remesh@0.9.0",
  "summary": "tris 1440, max_edge_mm 1.873"
}
```

## Verification

- [`tests/ops/mesh/test_remesh.py::test_edges_within_length_and_shape_kept`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_remesh.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.remesh --format json`
