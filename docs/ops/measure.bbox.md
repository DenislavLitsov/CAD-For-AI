# measure.bbox

Axis-aligned bounding box of any model, and an oriented box (best over hull directions).

**Stable** · version 1.0.0

Accepted model kinds include mesh, surface, pointcloud, brep, sketch, flat, asm, toolpath.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | any geometric model (assemblies at the pose, sketches and flats in model space). |
| `oriented` | `bool` | `false` | also compute the oriented box (obb_*). |
| `pose` | `dict[str, float \| str]` | `{}` | assembly joint values; home pose when empty. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `min_mm` | mm | vec3 | axis-aligned box, min corner |
| `max_mm` | mm | vec3 | axis-aligned box, max corner |
| `size_mm` | mm | vec3 | axis-aligned box size along x, y, z |
| `obb_center_mm` | mm | vec3 | oriented box centre |
| `obb_axes` | factor | mat3 | oriented box axes as rows, matched to x, y, z |
| `obb_size_mm` | mm | vec3 | oriented box size along its axes |

## Interpretation

Axis-aligned boxes are exact (B-rep optimal boxes, mesh vertices, sketch arcs at their extremes). Oriented:
the smallest box over the convex hull's face directions and principal axes (a rotated box gives its own
sizes; not always the minimum-volume box); B-reps pick the axes on their tessellation, extents exact.
Axes match x, y, z: an axis-aligned part gets the identity and obb_size_mm = size_mm.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai measure.bbox --json -` send just `params` on stdin.

```json
{
  "op": "measure.bbox",
  "params": {
    "model": "fixture:box"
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
    "max_mm": [
      5,
      10,
      30
    ],
    "min_mm": [
      -5,
      -10,
      0
    ],
    "size_mm": [
      10,
      20,
      30
    ]
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.bbox@1.0.0",
  "summary": "box 10 x 20 x 30 mm"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `size_mm[2]` | 30.0 | 1e-09 |
| `max_mm[2]` | 30.0 | 1e-09 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai measure.bbox --json -` send just `params` on stdin.

```json
{
  "op": "measure.bbox",
  "params": {
    "model": "fixture:box:x_mm=20,y_mm=10,z_mm=5",
    "oriented": true
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `obb_size_mm[0]` | 20.0 | 1e-06 |
| `obb_size_mm[2]` | 5.0 | 1e-06 |

## Verification

- [`tests/ops/measure/test_bbox.py::test_box_aabb`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_bbox.py)
- [`tests/ops/measure/test_bbox.py::test_rotated_box_obb_both_kernels`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_bbox.py)
- [`tests/ops/measure/test_bbox.py::test_exact_curved_boxes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_bbox.py)
- [`tests/ops/measure/test_bbox.py::test_assembly_at_pose`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_bbox.py)
- [`tests/ops/measure/test_bbox.py::test_brep_obb_invariant_under_rigid_motion`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_bbox.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.bbox --format json`
