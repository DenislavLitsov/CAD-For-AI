# measure.thickness

Local wall or gap thickness and the thinnest places.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid. |
| `of` | `material\|gap` | `"material"` | material (walls) or gap (empty space in the box). |
| `method` | `ray\|sphere\|layer` | `"ray"` | ray (normal), sphere (inscribed ball; edges by ray) or layer (in-plane). |
| `limit_mm` | `float mm >0` | `0.8` | thinner is thin (thin_area_mm2, spots). |
| `region` | `EntitySel \| None` | `null` | faces or bodies to sample; default all. |
| `voxel_mm` | `float mm >0 \| None` | `null` | sphere step or layer spacing; default limit_mm / 4. |
| `samples` | `int >=10 <=2e+06` | `20000` | surface samples. |
| `top_k` | `int >=0 <=100` | `5` | thin spots listed. |
| `sample_file` | `bool` | `false` | save finite samples with coordinates, thickness and area weights to files.samples (CSV). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `min_mm` | mm | scalar | thinnest sampled wall (or gap) |
| `p05_mm` | mm | scalar | 5th percentile, area-weighted |
| `median_mm` | mm | scalar | median, area-weighted |
| `max_mm` | mm | scalar | thickest sampled wall (or gap) |
| `thin_area_mm2` | mm2 | scalar | surface area whose thickness is below limit_mm |
| `spots` | table | map | thin places below limit_mm: n and top [at, thickness_mm, area_mm2, ref] |

[Diagnostics](../errors.md) include `E_REF_NOT_FOUND`, `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_GEOM_EMPTY`, `E_KERNEL_MISMATCH`.

## Example 1

the mesh tube 20/16 has 72-gon walls: 2 cos(pi/72) = 1.998096 mm by inward rays

Pass this object to the MCP tool `cad_call`. For `cadforai measure.thickness --json -` send just `params` on stdin.

```json
{
  "op": "measure.thickness",
  "params": {
    "limit_mm": 2.5,
    "model": "fixture:tube",
    "samples": 4000
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.001
  },
  "data": {
    "max_mm": 20,
    "median_mm": 1.998,
    "min_mm": 1.998,
    "p05_mm": 1.998,
    "spots": {
      "n": 1,
      "top": [
        {
          "area_mm2": 2262.051,
          "at": [
            2.69,
            9.63,
            7.72
          ],
          "ref": "tube.outer",
          "thickness_mm": 1.998
        }
      ]
    },
    "thin_area_mm2": 2262.051
  },
  "method": "sampled",
  "ok": true,
  "op": "measure.thickness@1.0.0",
  "summary": "min wall 1.998 mm at tube.outer, median 1.998 mm; 1 spot below 2.5 mm (ray, 4000 samples)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `min_mm` | 1.998096443 | 1e-06 |

## Verification

- [`tests/ops/measure/test_thickness.py::test_shelled_box_ray_is_two`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_thickness.py)
- [`tests/ops/measure/test_thickness.py::test_tube_brep_ray_is_two_within_chord`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_thickness.py)
- [`tests/ops/measure/test_thickness.py::test_tube_brep_sphere_within_half_voxel`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_thickness.py)
- [`tests/ops/measure/test_thickness.py::test_hollow_sphere_is_ro_minus_ri`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_thickness.py)
- [`tests/ops/measure/test_thickness.py::test_two_plates_gap_is_one_and_a_half`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_thickness.py)
- [`tests/ops/measure/test_thickness.py::test_layer_method_reads_in_plane_width`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_thickness.py)
- [`tests/ops/measure/test_thickness.py::test_region_limits_the_samples`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_thickness.py)
- [`tests/ops/measure/test_thickness.py::test_spots_name_the_thin_face`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_thickness.py)
- [`tests/ops/measure/test_thickness.py::test_thin_rod_thin_area_by_every_method`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_thickness.py)
- [`tests/ops/measure/test_thickness.py::test_sphere_and_layer_on_blocky_solids`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_thickness.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.thickness --format json`
