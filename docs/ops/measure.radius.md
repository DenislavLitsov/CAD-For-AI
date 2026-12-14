# measure.radius

Radius, diameter, centre and axis of a round face, circular edge or sketch arc.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `entity` | `EntitySel` | required | one cylinder, cone, sphere or torus face, circular edge, or sketch arc or circle (`<model>::<selector>`, e.g. bracket::hole.wall[0]). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `radius_mm` | mm | scalar | radius (cones: at the centroid's height; tori: the tube radius) |
| `diameter_mm` | mm | scalar | 2 x radius |
| `center_mm` | mm | vec3 | centre: on the axis at the centroid's height (spheres: the centre) |
| `axis` | factor | vec3 | axis direction, largest component positive (none for spheres) |
| `kind` | enum | scalar | cyl, cone, sphere, torus, circle or arc |
| `fit_rms_mm` | mm | scalar | meshes: rms of the primitive fit |

## Interpretation

Exact on B-reps (BRepAdaptor) and sketches; meshes fit a cylinder, cone, sphere or circle through the
vertices (fit_rms_mm), which lie on the true surface, so a tessellated hole gives its radius.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai measure.radius --json -` send just `params` on stdin.

```json
{
  "op": "measure.radius",
  "params": {
    "entity": "fixture:cylinder::cylinder.wall"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-09
  },
  "data": {
    "axis": [
      0,
      0,
      1
    ],
    "center_mm": [
      0,
      0,
      10
    ],
    "diameter_mm": 10,
    "fit_rms_mm": 0,
    "kind": "cyl",
    "radius_mm": 5
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.radius@1.0.0",
  "summary": "cyl r 5 mm (d 10 mm) cylinder.wall"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `radius_mm` | 5.0 | 1e-09 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai measure.radius --json -` send just `params` on stdin.

```json
{
  "op": "measure.radius",
  "params": {
    "entity": "fixture:plate_holes::hole.wall[1]"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `diameter_mm` | 5.0 | 1e-09 |

## Verification

- [`tests/ops/measure/test_radius.py::test_bracket_hole`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_radius.py)
- [`tests/ops/measure/test_radius.py::test_mesh_fits_polygon_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_radius.py)
- [`tests/ops/measure/test_radius.py::test_edges_spheres_and_sketch`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_radius.py)
- [`tests/ops/measure/test_radius.py::test_no_radius_is_an_error`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_radius.py)
- [`tests/ops/measure/test_radius.py::test_ambiguous_selection_lists_candidates`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_radius.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.radius --format json`
