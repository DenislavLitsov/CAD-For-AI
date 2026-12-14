# measure.curvature

Principal, mean and Gaussian curvature of faces; the tightest convex and concave radii.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `target` | `EntitySel` | required | a model (all faces) or faces, e.g. "part::faces(type=cyl)". |
| `at_mm` | `list[tuple[float, float, float]] \| None` | `null` | points to read (each takes the nearest point of the target). |
| `top_k` | `int >=0 <=100` | `5` | most curved places listed in spots. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `k1_per_mm` | per_mm | scalar | larger principal curvature (median over the target, or per at_mm point) |
| `k2_per_mm` | per_mm | scalar | smaller principal curvature |
| `mean_per_mm` | per_mm | scalar | mean curvature (k1 + k2) / 2 |
| `gauss_per_mm2` | per_mm2 | scalar | Gaussian curvature k1 k2 |
| `min_convex_radius_mm` | mm | scalar | tightest convex radius 1 / max k1 (null when nothing is convex) |
| `min_concave_radius_mm` | mm | scalar | tightest concave radius 1 / max -k2 (null when nothing is concave) |
| `spots` | table | map | most curved places: n and top [at, k1_per_mm, k2_per_mm, radius_mm, ref] |

## Interpretation

+ convex (boss), - concave (hole); k1 >= k2; without at_mm area-weighted medians. B-rep analytic faces
exact; mesh faces fitting a primitive exact, others discrete (mean = sum / 2, W_ESTIMATE).

[Diagnostics](../errors.md) include `E_REF_NOT_FOUND`, `E_PARAM_TYPE`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`.

## Example 1

a sphere r 10: both principal curvatures 1/10

Pass this object to the MCP tool `cad_call`. For `cadforai measure.curvature --json -` send just `params` on stdin.

```json
{
  "op": "measure.curvature",
  "params": {
    "target": "fixture:sphere"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-06
  },
  "data": {
    "gauss_per_mm2": 0.01,
    "k1_per_mm": 0.1,
    "k2_per_mm": 0.1,
    "mean_per_mm": 0.1,
    "min_concave_radius_mm": null,
    "min_convex_radius_mm": 10,
    "spots": {
      "n": 1,
      "top": [
        {
          "at": [
            -9.98,
            0.07,
            10.36
          ],
          "k1_per_mm": 0.1,
          "k2_per_mm": 0.1,
          "radius_mm": 10,
          "ref": "sphere.surface"
        }
      ]
    }
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.curvature@1.0.0",
  "summary": "k1 0.1, k2 0.1 1/mm (median); min convex r 10.000 mm, nothing concave"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `k1_per_mm` | 0.1 | 1e-06 |
| `k2_per_mm` | 0.1 | 1e-06 |
| `gauss_per_mm2` | 0.01 | 1e-06 |

## Verification

- [`tests/ops/measure/test_curvature.py::test_sphere_mesh`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_curvature.py)
- [`tests/ops/measure/test_curvature.py::test_sphere_brep`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_curvature.py)
- [`tests/ops/measure/test_curvature.py::test_cylinder_wall_mesh`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_curvature.py)
- [`tests/ops/measure/test_curvature.py::test_cylinder_wall_brep`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_curvature.py)
- [`tests/ops/measure/test_curvature.py::test_hole_is_concave`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_curvature.py)
- [`tests/ops/measure/test_curvature.py::test_at_points`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_curvature.py)
- [`tests/ops/measure/test_curvature.py::test_bracket_fillets_and_hole`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_curvature.py)
- [`tests/ops/measure/test_curvature.py::test_freeform_mesh_estimate`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_curvature.py)
- [`tests/ops/measure/test_curvature.py::test_torus_brep_medians_and_inner_equator`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_curvature.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.curvature --format json`
