# measure.symmetry

Mirror planes and rotation axes of a solid, scored by the distance to its mirror image.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid (a B-rep is tessellated; its tolerance adds twice the chord tolerance). |
| `max_planes` | `int >=0 <=64` | `7` | planes listed at most, best scores first. |
| `tol_mm` | `float mm >0` | `0.01` | largest Hausdorff distance between the surface and its image that still counts as symmetric. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `planes` | table | table | mirror planes: normal, offset_mm (along the normal), score_mm |
| `axes` | table | table | rotation axes: axis, point_mm, order (0 = any angle) |

## Interpretation

Planes pass through the volume centroid with normals along principal axes of inertia (or, for equal
moments, hull-face normals and their bisectors). score_mm is the largest distance from mirrored samples and
vertices to the surface. Rotation order n: turns by k 2 pi / n (k = 1, 2, 4, ...) within tol_mm (n <= 360).

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`.

## Example 1

a 10 x 20 x 30 box: three mirror planes and three 2-fold axes through its centre (0, 0, 15)

Pass this object to the MCP tool `cad_call`. For `cadforai measure.symmetry --json -` send just `params` on stdin.

```json
{
  "op": "measure.symmetry",
  "params": {
    "model": "fixture:box"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.01
  },
  "data": {
    "axes": {
      "cols": [
        "axis",
        "point_mm",
        "order"
      ],
      "rows": [
        [
          [
            1,
            0,
            0
          ],
          [
            0,
            0,
            15
          ],
          2
        ],
        [
          [
            0,
            1,
            0
          ],
          [
            0,
            0,
            15
          ],
          2
        ],
        [
          [
            0,
            0,
            1
          ],
          [
            0,
            0,
            15
          ],
          2
        ]
      ]
    },
    "planes": {
      "cols": [
        "normal",
        "offset_mm",
        "score_mm"
      ],
      "rows": [
        [
          [
            1,
            0,
            0
          ],
          0,
          0
        ],
        [
          [
            0,
            1,
            0
          ],
          0,
          0
        ],
        [
          [
            0,
            0,
            1
          ],
          15,
          0
        ]
      ]
    }
  },
  "method": "sampled",
  "ok": true,
  "op": "measure.symmetry@1.0.0",
  "summary": "3 mirror planes, 3 axes (highest: 2-fold axis) through [0.0, 0.0, 15.0]"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `axes[0].order` | 2 | 0 |
| `axes[1].order` | 2 | 0 |
| `axes[2].order` | 2 | 0 |
| `planes[2].offset_mm` | 15 | 1e-07 |
| `planes[0].score_mm` | 0 | 1e-07 |

## Verification

- [`tests/ops/measure/test_symmetry.py::test_box_has_three_planes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_symmetry.py)
- [`tests/ops/measure/test_symmetry.py::test_hexagonal_prism_planes_and_axis`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_symmetry.py)
- [`tests/ops/measure/test_symmetry.py::test_l_bracket_has_one_plane`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_symmetry.py)
- [`tests/ops/measure/test_symmetry.py::test_brep_cylinder_is_continuous`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_symmetry.py)
- [`tests/ops/measure/test_symmetry.py::test_tolerance_controls_acceptance`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_symmetry.py)
- [`tests/ops/measure/test_symmetry.py::test_principal_planes_come_first`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_symmetry.py)
- [`tests/ops/measure/test_symmetry.py::test_fine_polygon_orders`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_symmetry.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.symmetry --format json`
