# measure.section

Planar section of a solid: area, perimeter, centroid, second moments, width, flat model.

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | a B-rep (exact) or a mesh (polygon-exact). |
| `plane` | `PlaneSpec` | required | xy, yz, xz, plane:z=5 or plane(<planar face>). Plane axes x, y: xy and plane:z=c world x, y; yz and plane:x=c world y, z; xz and plane:y=c world x, z (normal -y); plane(face) the face frame. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | section area |
| `perimeter_mm` | mm | scalar | length of every boundary loop |
| `regions` | count | scalar | separate pieces (outer loops) |
| `holes` | count | scalar | holes (inner loops) |
| `centroid_mm` | mm | vec3 | area centroid, model frame |
| `ixx_mm4` | mm4 | scalar | second moment about the centroidal axis along the plane's x |
| `iyy_mm4` | mm4 | scalar | second moment about the centroidal axis along the plane's y |
| `ixy_mm4` | mm4 | scalar | product of area int x'y' dA about the centroid |
| `i1_mm4` | mm4 | scalar | smaller principal second moment |
| `i2_mm4` | mm4 | scalar | larger principal second moment |
| `j_mm4` | mm4 | scalar | polar moment ixx + iyy |
| `min_width_mm` | mm | scalar | width: smallest distance between parallel lines enclosing the section |

## Interpretation

A face lying in the plane belongs to the section: at a step the outlines of both sides are united (the whole
plate under a boss), bodies that meet count once. B-rep moments come from the exact section faces (ellipses,
splines), mesh moments from the polygons; i1 <= i2. A plane missing the solid is E_GEOM_EMPTY. models.section
is a flat model (layer SECTION, plane coordinates; export with io.write).

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_KERNEL_MISMATCH`, `E_MODEL_INVALID`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai measure.section --json -` send just `params` on stdin.

```json
{
  "op": "measure.section",
  "params": {
    "model": "fixture:box:x_mm=20,y_mm=10,z_mm=30",
    "plane": "plane:z=15"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm4": 8.333333333333334e-06,
    "rel": 1e-09
  },
  "data": {
    "area_mm2": 200,
    "centroid_mm": [
      0,
      0,
      15
    ],
    "holes": 0,
    "i1_mm4": 1666.67,
    "i2_mm4": 6666.67,
    "ixx_mm4": 1666.67,
    "ixy_mm4": 0,
    "iyy_mm4": 6666.67,
    "j_mm4": 8333.33,
    "min_width_mm": 10,
    "perimeter_mm": 60,
    "regions": 1
  },
  "method": "exact_mesh",
  "models": {
    "section": "box-section@v1"
  },
  "ok": true,
  "op": "measure.section@1.0.0",
  "summary": "section 200 mm2 in 1 region, ixx 1666.67, iyy 6666.67 mm4"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 200.0 | 1e-06 |
| `ixx_mm4` | 1666.666667 | 1e-05 |
| `iyy_mm4` | 6666.666667 | 1e-05 |

## Verification

- [`tests/ops/measure/test_section.py::test_rectangle_moments`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_section.py)
- [`tests/ops/measure/test_section.py::test_sphere_section_brep`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_section.py)
- [`tests/ops/measure/test_section.py::test_tube_and_bracket_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_section.py)
- [`tests/ops/measure/test_section.py::test_mesh_polygon_exact_and_flat`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_section.py)
- [`tests/ops/measure/test_section.py::test_tilted_cylinder_ellipse_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_section.py)
- [`tests/ops/measure/test_section.py::test_width_band_and_empty_or_open`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_section.py)
- [`tests/ops/measure/test_section.py::test_at_an_inner_step`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_section.py)
- [`tests/ops/measure/test_section.py::test_two_blocks_in_contact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_section.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.section --format json`
