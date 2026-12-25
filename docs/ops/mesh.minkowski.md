# mesh.minkowski

The Minkowski sum of two meshes (every point of a plus every point of b).

**Stable** · version 1.3.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `a` | `MeshIn` | required | the first mesh (B-reps are tessellated). |
| `b` | `MeshIn` | required | the second mesh; its origin is the reference point (centre a sphere on the origin to round a). |
| `max_body_pairs` | `int >=1 \| None` | `null` | optional maximum product of the two input body counts, checked before the sum. |
| `max_triangle_pairs` | `int >=1 \| None` | `null` | optional cap on the product of input triangle counts before the kernel runs. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the next version of a) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the Minkowski sum |
| `area_mm2` | mm2 | scalar | surface area of the result |
| `size_mm` | mm | vec3 | bounding box extents of the result |
| `bbox_min_mm` | mm | vec3 | minimum corner in model coordinates |
| `bbox_max_mm` | mm | vec3 | maximum corner in model coordinates |
| `body_pairs` | count | scalar | number of input body combinations before union |
| `bodies` | count | scalar | connected bodies after overlaps are united |
| `tris` | count | scalar | output triangles |
| `triangle_pairs` | count | scalar | input triangle count product before any kernel simplification |
| `bbox_error_mm` | mm | scalar | maximum departure from the sum of input bounding coordinates |

## Interpretation

Works on the supplied tessellations. Labels reset to <feature>.surface with W_NAMES_RESET.
Disconnected solids are combined in pairs before union. Concave inputs can be slow. For a ball,
mesh.offset is often faster. The triangle product is a workload proxy, not a byte limit.
Each minimum and maximum coordinate must agree with the sum of the input bounds.

[Diagnostics](../errors.md) include `E_TOO_LARGE`, `E_GEOM_OP_FAILED`, `E_PARAM_RANGE`, `W_NAMES_RESET`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.minkowski --json -` send just `params` on stdin.

```json
{
  "op": "mesh.minkowski",
  "params": {
    "a": "fixture:cube",
    "b": "fixture:cube:size_mm=2"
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
    "area_mm2": 864,
    "bbox_error_mm": 0,
    "bbox_max_mm": [
      6,
      6,
      12
    ],
    "bbox_min_mm": [
      -6,
      -6,
      0
    ],
    "bodies": 1,
    "body_pairs": 1,
    "size_mm": [
      12,
      12,
      12
    ],
    "triangle_pairs": 144,
    "tris": 12,
    "volume_mm3": 1728
  },
  "method": "exact_mesh",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "mesh.minkowski@1.3.0",
  "summary": "volume_mm3 1728, area_mm2 864, size_mm (12, 12, 12)",
  "warn": [
    {
      "code": "W_NAMES_RESET",
      "msg": "minkowski1: minkowski drops entity names; the result is minkowski1.surface"
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 1728.0 | 1e-06 |
| `triangle_pairs` | 144 | 0 |
| `bbox_error_mm` | 0 | 1e-09 |

## Example 2

two separated 11 mm cubes

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.minkowski --json -` send just `params` on stdin.

```json
{
  "op": "mesh.minkowski",
  "params": {
    "a": "fixture:two_boxes:gap_mm=3",
    "b": "fixture:cube:size_mm=1",
    "max_body_pairs": 2
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `bodies` | 2 | 0 |
| `body_pairs` | 2 | 0 |
| `volume_mm3` | 2662.0 | 1e-06 |

## Verification

- [`tests/ops/mesh/test_minkowski.py::test_box_plus_box_is_a_box`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_minkowski.py)
- [`tests/ops/mesh/test_minkowski.py::test_cube_plus_sphere_is_the_rounded_cube`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_minkowski.py)
- [`tests/ops/mesh/test_minkowski.py::test_concave_sum_preserves_the_missing_corner`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_minkowski.py)
- [`tests/ops/mesh/test_minkowski.py::test_distributed_sum_unites_overlap`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_minkowski.py)
- [`tests/ops/mesh/test_minkowski.py::test_multiple_cavities_and_islands_at_tool_limits`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_minkowski.py)
- [`tests/integration/test_imported_mesh_limits.py::test_minkowski_stl_void_orientation_and_world_offsets`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_imported_mesh_limits.py)
- [`tests/integration/test_imported_mesh_limits.py::test_reject_large_body_product_before_any_native_sum`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_imported_mesh_limits.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.minkowski --format json`
