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

## Interpretation

Plane cuts and volume use exact input coordinates. The output mesh uses float64.
Supports 8192 input triangles total and bounded partition work. Rejects zero-volume results.
Faces keep their names, numbered and tagged as by mesh.boolean. Vertex attributes are dropped. Use
mesh.boolean for larger inputs.

[Diagnostics](../errors.md) include `E_TOO_LARGE`, `E_GEOM_EMPTY`, `E_MODEL_INVALID`, `E_GEOM_OP_FAILED`, `W_ATTRIBUTES_LOST`.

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
    "volume_mm3": 500
  },
  "method": "rational_csg",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "mesh.boolean_exact@1.0.0",
  "summary": "volume_mm3 500"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 500.0 | 5e-10 |

## Verification

- [`tests/ops/mesh/test_exact.py::test_box_clipping`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_exact.py)
- [`tests/ops/mesh/test_exact.py::test_bore_and_rotation`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_exact.py)
- [`tests/ops/mesh/test_exact.py::test_overlap_and_thin_sliver`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_exact.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.boolean_exact --format json`
