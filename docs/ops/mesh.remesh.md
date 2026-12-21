# mesh.remesh

Split a mesh's edges until none is longer than edge_mm (shape, labels and channels kept).

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the mesh (B-reps are tessellated). |
| `edge_mm` | `float mm >0` | required | longest edge allowed. |
| `triangle_limit` | `int >=1 \| None` | `null` | optional per-call maximum count. Cannot raise settings.max_tris. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `tris` | count | scalar | triangles of the result |
| `max_edge_mm` | mm | scalar | longest edge of the result |
| `tris_before` | count | scalar | input triangle count |
| `triangle_limit` | count | scalar | effective cap for input and subdivision passes |
| `growth_ratio` | ratio | scalar | final triangles divided by the input count |
| `volume_delta_mm3` | mm3 | scalar | signed output minus input volume |
| `area_delta_mm2` | mm2 | scalar | signed output minus input surface area |
| `bbox_error_mm` | mm | scalar | largest absolute change of a bounding coordinate |
| `euler_characteristic` | count | scalar | vertices minus edges plus triangles across all shells |
| `bodies` | count | scalar | connected components retained through subdivision |

## Interpretation

Planar subdivision preserves the input shape. Regular faces use equal divisions. Mixed scales use
edge bisection. Short edges stay in place without relaxation. The triangle limit is checked before
each pass. E_TOO_LARGE suggests a conservative edge_mm when uniform subdivision can fit.
Body count, Euler characteristic, bounds, area and volume are checked on the input tessellation.
This does not restore curvature lost in the original mesh.

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_TOO_LARGE`, `E_PARAM_RANGE`.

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
    "bbox_error_mm": 0,
    "bodies": 1,
    "euler_characteristic": 2,
    "growth_ratio": 64,
    "max_edge_mm": 1.768,
    "triangle_limit": 5000000,
    "tris": 768,
    "tris_before": 12,
    "volume_delta_mm3": 0
  },
  "method": "exact_mesh",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "mesh.remesh@1.0.0",
  "summary": "tris 768, max_edge_mm 1.768, tris_before 12"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `tris` | 768 | 0 |
| `max_edge_mm` | 1.767766953 | 1e-08 |
| `volume_delta_mm3` | 0 | 1e-08 |
| `euler_characteristic` | 2 | 0 |
| `bbox_error_mm` | 0 | 1e-08 |

## Example 2

Bound the mesh size for this call without changing project settings.

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.remesh --json -` send just `params` on stdin.

```json
{
  "op": "mesh.remesh",
  "params": {
    "edge_mm": 4,
    "model": "fixture:cube",
    "triangle_limit": 200
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `tris` | 192 | 0 |
| `growth_ratio` | 16 | 0 |
| `triangle_limit` | 200 | 0 |

## Verification

- [`tests/ops/mesh/test_remesh.py::test_edges_within_length_and_shape_kept`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_remesh.py)
- [`tests/ops/mesh/test_remesh.py::test_budget_is_checked_before_each_split`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_remesh.py)
- [`tests/ops/mesh/test_remesh.py::test_adaptive_channel_seams`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_remesh.py)
- [`tests/ops/mesh/test_remesh.py::test_remesh_preserves_through_holes_and_islands`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_remesh.py)
- [`tests/integration/test_imported_mesh_limits.py::test_remesh_reopened_thin_walls_and_separate_bodies`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_imported_mesh_limits.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.remesh --format json`
