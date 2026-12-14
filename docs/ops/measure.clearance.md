# measure.clearance

Smallest gap and interference volume between two entities, parts or models.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep, asm.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `a` | `EntitySel` | required | a model, "model::selector" (faces, edges, bodies, points) or "asm::part/all". |
| `b` | `EntitySel` | required | the other target, same forms. |
| `search_mm` | `float mm >0` | `5.0` | larger gaps read search_mm, a lower bound (no points, W_ESTIMATE). |
| `pose` | `dict[str, float \| str]` | `{}` | joint values for assembly targets, e.g. {"hinge": "90deg"}. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `min_gap_mm` | mm | scalar | smallest distance (0 when they overlap; farther: search_mm, an estimate) |
| `interference_mm3` | mm3 | scalar | volume shared by the two solids |
| `point_a_mm` | mm | vec3 | closest point on a (inside the overlap when they interfere) |
| `point_b_mm` | mm | vec3 | closest point on b |
| `ref_a` | ref | scalar | entity of a at point_a_mm |
| `ref_b` | ref | scalar | entity of b at point_b_mm |

## Interpretation

Two B-reps exact (BRepExtrema, common volume); else meshes (min_gap, closest pairs, crossings,
intersection). Solids are volumes: 0 when they touch, cross or one lies inside the other.

[Diagnostics](../errors.md) include `E_REF_NOT_FOUND`, `E_PARAM_TYPE`, `E_KERNEL_MISMATCH`, `E_GEOM_OP_FAILED`.

## Example 1

the two 10 mm cubes of the fixture stand 0.5 mm apart

Pass this object to the MCP tool `cad_call`. For `cadforai measure.clearance --json -` send just `params` on stdin.

```json
{
  "op": "measure.clearance",
  "params": {
    "a": "fixture:two_boxes::body(min=x)",
    "b": "fixture:two_boxes::body(max=x)"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
  },
  "data": {
    "interference_mm3": 0,
    "min_gap_mm": 0.5,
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
  "op": "measure.clearance@1.0.0",
  "summary": "min gap 0.500 mm between box_a.side[+x] and box_b.side[-x]"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `min_gap_mm` | 0.5 | 1e-06 |
| `interference_mm3` | 0.0 | 1e-06 |

## Verification

- [`tests/ops/measure/test_clearance.py::test_one_mm_overlap_is_100_mm3`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_clearance.py)
- [`tests/ops/measure/test_clearance.py::test_cubes_half_a_mm_apart`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_clearance.py)
- [`tests/ops/measure/test_clearance.py::test_brep_exact_gap_and_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_clearance.py)
- [`tests/ops/measure/test_clearance.py::test_bodies_of_one_model`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_clearance.py)
- [`tests/ops/measure/test_clearance.py::test_assembly_parts_at_two_poses`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_clearance.py)
- [`tests/ops/measure/test_clearance.py::test_faces_and_points`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_clearance.py)
- [`tests/ops/measure/test_clearance.py::test_search_limit`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_clearance.py)
- [`tests/ops/measure/test_clearance.py::test_part_inside_another_brep`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_clearance.py)
- [`tests/ops/measure/test_clearance.py::test_crossing_faces_and_edges_mesh`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_clearance.py)
- [`tests/ops/measure/test_clearance.py::test_bodies_sharing_labels`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_clearance.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.clearance --format json`
