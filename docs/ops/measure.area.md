# measure.area

Area of faces, bodies or closed sketch profiles, and of their shadow along a direction.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `target` | `EntitySel` | required | faces (`<model>::<selector>`), a whole model or part (its surface), or sketch and flat entities (the closed profiles they form; a whole sketch is all of its profiles). |
| `projected` | `Dir3 \| None` | `null` | direction to project along: projected_area_mm2 is the area of the shadow (overlaps once). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | total area of the selected faces, bodies or closed profiles |
| `projected_area_mm2` | mm2 | scalar | area of their shadow on the plane normal to `projected` |

## Interpretation

B-rep areas are exact (BRepGProp), mesh areas polygon-exact, sketch profiles exact (arcs included).
Shadows of meshes are exact unions of the projected triangles; B-rep shadows are taken from the
tessellation (accuracy key projected_area_mm2) unless a single planar face is measured.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai measure.area --json -` send just `params` on stdin.

```json
{
  "op": "measure.area",
  "params": {
    "target": "fixture:cube"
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
    "area_mm2": 600
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.area@1.0.0",
  "summary": "area 600 mm2"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 600.0 | 1e-06 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai measure.area --json -` send just `params` on stdin.

```json
{
  "op": "measure.area",
  "params": {
    "projected": [
      0,
      0,
      1
    ],
    "target": "fixture:box"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 2200.0 | 1e-06 |
| `projected_area_mm2` | 200.0 | 1e-06 |

## Verification

- [`tests/ops/measure/test_area.py::test_sphere_brep_area`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_area.py)
- [`tests/ops/measure/test_area.py::test_cube_faces_and_projection`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_area.py)
- [`tests/ops/measure/test_area.py::test_sketch_profile_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_area.py)
- [`tests/ops/measure/test_area.py::test_mesh_sphere_polygon_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_area.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.area --format json`
