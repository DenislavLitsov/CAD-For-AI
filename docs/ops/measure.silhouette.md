# measure.silhouette

The outline of a solid seen from a standard view (size, area, loops) as a sketch.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid (a B-rep is tessellated at tess_tol_mm). |
| `view` | `top\|bottom\|front\|back\|left\|right` | `"top"` | top looks along -z, bottom +z, front +y, back -y, right -x, left +x (ISO first angle). |
| `simplify_mm` | `float mm >=0` | `0.05` | the sketch's outline drops vertices closer than this to their neighbours' chord (0 keeps all). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `width_mm` | mm | scalar | outline extent along the view's horizontal (image right) |
| `height_mm` | mm | scalar | outline extent along the view's vertical (image up) |
| `area_mm2` | mm2 | scalar | area inside the outline (the projected area) |
| `loops` | count | scalar | closed outline loops: outer outlines and holes seen through |

## Interpretation

Manifold.project of the solid turned so the view looks along -z: exact on meshes; sizes from the
unsimplified outline. models.out: a sketch <model>-silhouette on the view plane through the origin
(x_dir = image right, normal toward the viewer), a polyline per loop.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`.

## Example 1

the 10 x 20 x 30 box seen from the top

Pass this object to the MCP tool `cad_call`. For `cadforai measure.silhouette --json -` send just `params` on stdin.

```json
{
  "op": "measure.silhouette",
  "params": {
    "model": "fixture:box",
    "view": "top"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 2e-08
  },
  "data": {
    "area_mm2": 200,
    "height_mm": 20,
    "loops": 1,
    "width_mm": 10
  },
  "method": "exact_mesh",
  "models": {
    "out": "box-silhouette@v1"
  },
  "ok": true,
  "op": "measure.silhouette@1.0.0",
  "summary": "top: 10.000 x 20.000 mm, area 200.000 mm2, 1 loop"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `width_mm` | 10.0 | 1e-09 |
| `height_mm` | 20.0 | 1e-09 |
| `area_mm2` | 200.0 | 1e-09 |

## Verification

- [`tests/ops/measure/test_silhouette.py::test_box_from_the_top`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_silhouette.py)
- [`tests/ops/measure/test_silhouette.py::test_sphere_is_its_equator`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_silhouette.py)
- [`tests/ops/measure/test_silhouette.py::test_sphere_brep_within_tessellation`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_silhouette.py)
- [`tests/ops/measure/test_silhouette.py::test_views_and_frames`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_silhouette.py)
- [`tests/ops/measure/test_silhouette.py::test_holes_seen_through_and_the_sketch`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_silhouette.py)
- [`tests/ops/measure/test_silhouette.py::test_input_name_keeps_the_solid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_silhouette.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.silhouette --format json`
