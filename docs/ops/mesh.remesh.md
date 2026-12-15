# mesh.remesh

Split a mesh's edges until none is longer than edge_mm (shape, labels and channels kept).

**Beta** · version 0.10.0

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
| `tris_before` | count | scalar | input triangle count |
| `volume_delta_mm3` | mm3 | scalar | signed output minus input volume |
| `area_delta_mm2` | mm2 | scalar | signed output minus input surface area |

## Interpretation

Planar subdivision preserves the input shape. Regular faces use equal divisions. Mixed scales use
edge bisection. Short edges stay in place without relaxation. The triangle limit is checked before
each pass. E_TOO_LARGE suggests a conservative edge_mm when uniform subdivision can fit.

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
    "area_delta_mm2": 0,
    "max_edge_mm": 1.768,
    "tris": 768,
    "tris_before": 12,
    "volume_delta_mm3": 0
  },
  "method": "exact_mesh",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "mesh.remesh@0.10.0",
  "summary": "tris 768, max_edge_mm 1.768, tris_before 12"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `tris` | 768 | 0 |
| `max_edge_mm` | 1.767766953 | 1e-08 |
| `volume_delta_mm3` | 0 | 1e-08 |

## Verification

- [`tests/ops/mesh/test_remesh.py::test_edges_within_length_and_shape_kept`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_remesh.py)
- [`tests/ops/mesh/test_remesh.py::test_budget_is_checked_before_each_split`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_remesh.py)
- [`tests/ops/mesh/test_remesh.py::test_adaptive_channel_seams`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_remesh.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.remesh --format json`
