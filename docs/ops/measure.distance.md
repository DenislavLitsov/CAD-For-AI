# measure.distance

Minimum or maximum distance between entities, models, assembly parts or sketch entities.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `a` | `EntitySel` | required | a model, `<model>::<selector>`, `asm::part/<selector>`, `sk::e3` or point(x,y,z). |
| `b` | `EntitySel` | required | second side, as a. |
| `mode` | `min\|max` | `"min"` | min: closest points (0 when solids overlap or nest); max: farthest points. |
| `search_mm` | `float mm >0 \| None` | `null` | search limit: a larger gap returns search_mm (a lower bound) with W_ESTIMATE. |
| `pose` | `dict[str, float \| str]` | `{}` | assembly joint values; home pose when empty. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `distance_mm` | mm | scalar | minimum (or maximum) distance |
| `point_a_mm` | mm | vec3 | the closest (farthest) point on a |
| `point_b_mm` | mm | vec3 | the closest (farthest) point on b |
| `ref_a` | ref | scalar | the face, edge, vertex or entity of a the point lies on |
| `ref_b` | ref | scalar | the face, edge, vertex or entity of b the point lies on |

## Interpretation

Models and parts are solids (no ref for one containing the other side), faces and edges surfaces. Exact on
B-reps, sketches and constructs, polygon-exact on meshes, tess on tessellations.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai measure.distance --json -` send just `params` on stdin.

```json
{
  "op": "measure.distance",
  "params": {
    "a": "fixture:two_boxes::box_a.side[+x]",
    "b": "fixture:two_boxes::box_b.side[-x]"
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
    "distance_mm": 0.5,
    "point_a_mm": [
      -0.25,
      -5,
      0
    ],
    "point_b_mm": [
      0.25,
      -5,
      0
    ],
    "ref_a": "box_a.side[+x]",
    "ref_b": "box_b.side[-x]"
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.distance@1.0.0",
  "summary": "distance 0.5 mm (box_a.side[+x] to box_b.side[-x])"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `distance_mm` | 0.5 | 1e-09 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai measure.distance --json -` send just `params` on stdin.

```json
{
  "op": "measure.distance",
  "params": {
    "a": "point(0,0,30)",
    "b": "fixture:cube"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `distance_mm` | 20.0 | 1e-09 |

## Example 3

Pass this object to the MCP tool `cad_call`. For `cadforai measure.distance --json -` send just `params` on stdin.

```json
{
  "op": "measure.distance",
  "params": {
    "a": "fixture:cube",
    "b": "point(0,0,30)",
    "mode": "max"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `distance_mm` | 30.82207 | 1e-06 |

## Verification

- [`tests/ops/measure/test_distance.py::test_cubes_half_mm_apart`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_distance.py)
- [`tests/ops/measure/test_distance.py::test_point_to_sphere`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_distance.py)
- [`tests/ops/measure/test_distance.py::test_two_spheres`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_distance.py)
- [`tests/ops/measure/test_distance.py::test_skew_segments_closed_form`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_distance.py)
- [`tests/ops/measure/test_distance.py::test_assembly_arm_two_poses`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_distance.py)
- [`tests/ops/measure/test_distance.py::test_sketch_circles`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_distance.py)
- [`tests/ops/measure/test_distance.py::test_max_mode`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_distance.py)
- [`tests/ops/measure/test_distance.py::test_far_constructs_nested_solids_and_search`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_distance.py)
- [`tests/ops/measure/test_distance.py::test_tessellated_mesh_is_tess`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_distance.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.distance --format json`
