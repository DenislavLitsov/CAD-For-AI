# measure.ray

Every surface a ray crosses within max_mm: distance, point, face and normal per hit.

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | a B-rep or a mesh. |
| `origin_mm` | `tuple[float, float, float] mm` | required | start of the ray [x, y, z]. |
| `dir` | `Dir3` | required | direction (+x -x +y -y +z -z or [x,y,z]). |
| `max_mm` | `float mm >0` | `1000` | length of the ray. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `hits` | table | table | per hit, nearest first: distance_mm, at_mm, ref (face), normal (outward) |

## Interpretation

B-reps: IntCurvesFace_ShapeIntersector (exact); meshes: Manifold.ray_cast. A ray through an edge reports
one hit. Hits alternate entering (normal against the ray) and leaving the material.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai measure.ray --json -` send just `params` on stdin.

```json
{
  "op": "measure.ray",
  "params": {
    "dir": [
      0,
      0,
      -1
    ],
    "model": "fixture:cube",
    "origin_mm": [
      0,
      0,
      20
    ]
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
    "hits": {
      "cols": [
        "distance_mm",
        "at_mm",
        "ref",
        "normal"
      ],
      "rows": [
        [
          10,
          [
            0,
            0,
            10
          ],
          "cube.top",
          [
            0,
            0,
            1
          ]
        ],
        [
          20,
          [
            0,
            0,
            0
          ],
          "cube.bottom",
          [
            0,
            0,
            -1
          ]
        ]
      ]
    }
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.ray@1.0.0",
  "summary": "2 hits, first at 10 mm on cube.top"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `hits[0].distance_mm` | 10.0 | 1e-09 |
| `hits[1].distance_mm` | 20.0 | 1e-09 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai measure.ray --json -` send just `params` on stdin.

```json
{
  "op": "measure.ray",
  "params": {
    "dir": [
      1,
      0,
      0
    ],
    "max_mm": 50,
    "model": "fixture:tube",
    "origin_mm": [
      -20,
      0,
      10
    ]
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `hits[0].distance_mm` | 10.0 | 1e-09 |
| `hits[3].distance_mm` | 30.0 | 1e-09 |

## Verification

- [`tests/ops/measure/test_ray.py::test_cube_through`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_ray.py)
- [`tests/ops/measure/test_ray.py::test_sphere_and_hole_both_kernels`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_ray.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.ray --format json`
