# measure.point

Whether a point is inside a solid, its distance to the surface and the nearest point.

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | a B-rep or a mesh. |
| `at_mm` | `tuple[float, float, float] mm` | required | the point [x, y, z]. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `inside` | bool | scalar | the point lies inside the solid (or on its surface) |
| `distance_mm` | mm | scalar | distance from the point to the surface |
| `nearest_mm` | mm | vec3 | nearest point of the surface |
| `ref` | ref | scalar | the face the nearest point lies on |

## Interpretation

B-reps: BRepClass3d and BRepExtrema on the exact faces; meshes: winding number and exact point-triangle
distances. A point on the surface (within 1e-9 x the model size) counts as inside.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai measure.point --json -` send just `params` on stdin.

```json
{
  "op": "measure.point",
  "params": {
    "at_mm": [
      0,
      0,
      20
    ],
    "model": "fixture:cube"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-09,
    "rel": 1e-09
  },
  "data": {
    "distance_mm": 10,
    "inside": false,
    "nearest_mm": [
      0,
      0,
      10
    ],
    "ref": "cube.top"
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.point@1.0.0",
  "summary": "outside, 10 mm from cube.top"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `distance_mm` | 10.0 | 1e-09 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai measure.point --json -` send just `params` on stdin.

```json
{
  "op": "measure.point",
  "params": {
    "at_mm": [
      1,
      2,
      3
    ],
    "model": "fixture:cube"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `distance_mm` | 3.0 | 1e-09 |

## Verification

- [`tests/ops/measure/test_point.py::test_cube_inside_and_outside`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_point.py)
- [`tests/ops/measure/test_point.py::test_sphere_both_kernels`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_point.py)
- [`tests/ops/measure/test_point.py::test_open_and_inside_out_breps_have_no_inside`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_point.py)
- [`tests/ops/measure/test_point.py::test_kind_specific_fix`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_point.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.point --format json`
