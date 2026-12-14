# measure.length

Length of edges and curves; perimeter, outer and hole boundaries of faces and profiles.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `entity` | `EntitySel` | required | edges or faces (`<model>::<selector>`) or sketch and flat entities (a whole sketch: all of them). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `length_mm` | mm | scalar | total length of the selected edges and curves (faces: perimeter) |
| `perimeter_mm` | mm | scalar | faces and closed profiles: their whole boundary (seams left out) |
| `outer_mm` | mm | scalar | faces and closed profiles: the outer boundary |
| `inner_mm` | mm | scalar | faces and closed profiles: the boundaries of their holes |

## Interpretation

B-rep edges are exact (BRepGProp), mesh edges polygon-exact, sketch lines, arcs and circles exact. On faces
the boundary is geometric: the seam of a periodic face does not count (a cylinder wall is its two rims);
on mesh faces holes are told apart from the outer boundary on planar faces only.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai measure.length --json -` send just `params` on stdin.

```json
{
  "op": "measure.length",
  "params": {
    "entity": "fixture:cube::cube.top"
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
    "inner_mm": 0,
    "length_mm": 40,
    "outer_mm": 40,
    "perimeter_mm": 40
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.length@1.0.0",
  "summary": "length 40 mm"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `length_mm` | 40.0 | 1e-06 |
| `perimeter_mm` | 40.0 | 1e-06 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai measure.length --json -` send just `params` on stdin.

```json
{
  "op": "measure.length",
  "params": {
    "entity": "fixture:cube::edges(all)"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `length_mm` | 120.0 | 1e-06 |

## Verification

- [`tests/ops/measure/test_length.py::test_circle_entity_and_edge`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_length.py)
- [`tests/ops/measure/test_length.py::test_helix_brep`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_length.py)
- [`tests/ops/measure/test_length.py::test_face_perimeters`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_length.py)
- [`tests/ops/measure/test_length.py::test_sketch_profile_with_hole`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_length.py)
- [`tests/ops/measure/test_length.py::test_tessellated_perimeter_band`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_length.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.length --format json`
