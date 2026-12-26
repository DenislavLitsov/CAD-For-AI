# mesh.boolean_exact

Union, cut or intersect meshes in exact rational arithmetic.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `a` | `MeshIn` | required | the first operand. |
| `b` | `MeshIn` | required | the second operand. |
| `op` | `union\|cut\|intersect` | required | union, cut (a minus b) or intersect. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the next version of a; for op=intersect the name of a with -boolean_exact added) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the result (exact rational arithmetic) |
| `bodies` | count | scalar | separate pieces of material, 0 when only a film is left |

## Interpretation

Cuts and volume are exact. Faces that miss each other only by the rounding of their numbers (1e-11 of the
largest coordinate) count as flush; accuracy says what that may change. Films that the 7 digits of an STL file
leave beside a body are taken out (W_SLIVERS_REMOVED), though volume_mm3 counts them. A union joins all that
touches, also bodies of one part. The mesh (float64) has to pass check.solid, but for slivers where the shape
itself is that thin. What it rejects, like a solid that touches itself along an edge only, is an error that
states the place and the volume.
Up to 8192 input triangles in total, fewer on finely curved parts (work limit). Faces keep names, tags and
materials. Vertex data (uv, colours) is dropped. On ordinary parts mesh.boolean gives the same result faster.
Use this op for overlaps below 0.001 mm3, which mesh.boolean drops, and to confirm a volume: both kernels have
to agree on it.

[Diagnostics](../errors.md) include `E_TOO_LARGE`, `E_GEOM_EMPTY`, `E_MODEL_INVALID`, `E_GEOM_OP_FAILED`, `W_SLIVERS_REMOVED`, `W_BODIES_FAULTY`, `W_ATTRIBUTES_LOST`.

## Example 1

rational arithmetic: cube 10 minus the same cube shifted 5 in x leaves 10 x 10 x 5 = 500 exactly

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.boolean_exact --json -` send just `params` on stdin.

```json
{
  "op": "mesh.boolean_exact",
  "params": {
    "a": "fixture:cube",
    "b": "fixture:mesh_cube_shifted:dx_mm=5",
    "op": "cut"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-12
  },
  "data": {
    "bodies": 1,
    "volume_mm3": 500
  },
  "method": "rational_csg",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "mesh.boolean_exact@1.0.0",
  "summary": "volume_mm3 500, bodies 1"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 500.0 | 5e-10 |

## Verification

- [`tests/ops/mesh/test_exact.py::test_box_clipping`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_exact.py)
- [`tests/ops/mesh/test_exact.py::test_bore_and_rotation`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_exact.py)
- [`tests/ops/mesh/test_exact.py::test_overlap_and_thin_sliver`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_exact.py)
- [`tests/ops/mesh/test_exact.py::test_every_pair_of_small_stepped_parts`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_exact.py)
- [`tests/ops/mesh/test_exact.py::test_parts_that_were_turned_together`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_exact.py)
- [`tests/ops/mesh/test_exact.py::test_round_and_tilted_cuts_are_valid_solids`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_exact.py)
- [`tests/ops/mesh/test_exact.py::test_a_part_that_touches_itself`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_exact.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.boolean_exact --format json`
