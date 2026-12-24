# measure.deviation

Hausdorff and signed deviation of b from a: models, scans or 2D outlines.

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh, surface, pointcloud, sketch, flat.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `a` | `GeomIn` | required | the reference: solid, surface, point cloud, sketch or flat. |
| `b` | `GeomIn` | required | the compared geometry (a scan may be a cloud). |
| `align` | `none\|pca\|icp` | `"none"` | none, pca (principal axes) or icp (pca, then closest points): moves b. |
| `samples` | `int >=10 <=2e+06` | `20000` | area-weighted samples per surface (clouds use their points). |
| `signed` | `bool` | `true` | + where b lies outside a (along a's normal), - inside. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `hausdorff_mm` | mm | scalar | largest distance either way; a cloud against a surface: from the cloud's points |
| `a_to_b_max_mm` | mm | scalar | largest distance from a (samples and vertices, points or outline) to b |
| `b_to_a_max_mm` | mm | scalar | largest distance from b (samples and vertices, points or outline) to a |
| `mean_mm` | mm | scalar | area-weighted mean deviation of b from a (signed: + where b lies outside a) |
| `rms_mm` | mm | scalar | root mean square deviation of b from a |
| `p95_mm` | mm | scalar | 95th percentile of \|deviation\| of b from a |
| `overlap_ratio` | ratio | scalar | area (2D) or volume (solids) of a and b / of a or b; null otherwise |
| `worst` | table | map | largest deviations: n and top [at, deviation_mm, ref] |
| `transform` | factor | list | 4x4 rigid transform applied to b before measuring (align) |

## Interpretation

Maxima also read vertices; each declares its own accuracy. A cloud is read at its points.
2D: overlap_ratio = area(a and b) / area(a or b).

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_PARAM_RANGE`.

## Example 1

b is 0.5 mm wider on each x side of a 10 x 20 x 30 box

Pass this object to the MCP tool `cad_call`. For `cadforai measure.deviation --json -` send just `params` on stdin.

```json
{
  "op": "measure.deviation",
  "params": {
    "a": "fixture:box",
    "b": "fixture:box:x_mm=11",
    "samples": 4000
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "a_to_b_max_mm": 1.1,
    "abs_mm": 1e-06,
    "b_to_a_max_mm": 1.1,
    "hausdorff_mm": 1.1
  },
  "data": {
    "a_to_b_max_mm": 0.5,
    "b_to_a_max_mm": 0.5,
    "hausdorff_mm": 0.5,
    "mean_mm": 0.2715,
    "overlap_ratio": 0.9091,
    "p95_mm": 0.5,
    "rms_mm": 0.366,
    "worst": {
      "n": 2,
      "top": [
        {
          "at": [
            -5.5,
            -9.98,
            8.39
          ],
          "deviation_mm": 0.5,
          "ref": "box.side[-x]"
        },
        {
          "at": [
            5.5,
            -9.97,
            25.65
          ],
          "deviation_mm": 0.5,
          "ref": "box.side[+x]"
        }
      ]
    }
  },
  "files": {
    "signed_map": ".cadforai/out/r-<id>-signed_map.npz"
  },
  "method": "sampled",
  "more": [
    "data.transform"
  ],
  "ok": true,
  "op": "measure.deviation@1.0.0",
  "summary": "hausdorff 0.500 mm, signed mean 0.271 mm, rms 0.366 mm, p95 0.500 mm (4000 samples)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `hausdorff_mm` | 0.5 | 1e-06 |
| `b_to_a_max_mm` | 0.5 | 1e-06 |

## Verification

- [`tests/ops/measure/test_deviation.py::test_signed_map_file`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_deviation.py)
- [`tests/ops/measure/test_deviation.py::test_spheres_r10_r105`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_deviation.py)
- [`tests/ops/measure/test_deviation.py::test_concentric_spheres_signed`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_deviation.py)
- [`tests/ops/measure/test_deviation.py::test_sphere_vs_its_tessellation_within_sagitta`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_deviation.py)
- [`tests/ops/measure/test_deviation.py::test_scan_cloud_on_larger_sphere`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_deviation.py)
- [`tests/ops/measure/test_deviation.py::test_scan_cloud_on_larger_sphere_brep`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_deviation.py)
- [`tests/ops/measure/test_deviation.py::test_concentric_squares_2d`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_deviation.py)
- [`tests/ops/measure/test_deviation.py::test_icp_recovers_a_shift`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_deviation.py)
- [`tests/ops/measure/test_deviation.py::test_spike_vertex_counts_in_the_maxima`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_deviation.py)
- [`tests/ops/measure/test_deviation.py::test_bspline_spheres_project_exactly`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_deviation.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.deviation --format json`
