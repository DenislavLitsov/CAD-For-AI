# mesh.decimate

Reduce triangles within a tolerance or to a target count; reports the Hausdorff distance.

**Stable** · version 1.0.0

Accepted model kinds include mesh, surface, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SurfaceIn` | required | a mesh, a surface (open edges and label borders kept) or a brep (the result is then a mesh). |
| `tol_mm` | `float mm >0 \| None` | `null` | largest deviation; the measured Hausdorff distance stays within it. |
| `target_tris` | `int \| None` | `null` | largest triangle count; unreachable: E_GEOM_OP_FAILED with the count reached as retry. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

Choose at most one of `tol_mm`, `target_tris`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `tris_before` | count | scalar | triangles of the input |
| `tris_after` | count | scalar | triangles of the result |
| `hausdorff_mm` | mm | scalar | symmetric Hausdorff distance input <-> result (20k samples a side) |
| `steps` | count | scalar | simplify or collapse passes (tol_mm), bisection steps (target_tris) |

## Interpretation

Labels, UVs, colours and materials are kept. hausdorff_mm is measured on 20k samples a side.

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.decimate --json -` send just `params` on stdin.

```json
{
  "op": "mesh.decimate",
  "params": {
    "model": "fixture:sphere",
    "tol_mm": 0.05
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.26
  },
  "data": {
    "hausdorff_mm": 0.03,
    "tris_after": 2826,
    "tris_before": 5040
  },
  "method": "sampled",
  "models": {
    "out": "sphere@v1"
  },
  "more": [
    "data.steps"
  ],
  "ok": true,
  "op": "mesh.decimate@1.0.0",
  "summary": "tris_before 5040, tris_after 2826, hausdorff_mm 0.03"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `tris_before` | 5040 | 0 |

## Verification

- [`tests/ops/mesh/test_decimate.py::test_sphere_within_tolerance`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_decimate.py)
- [`tests/ops/mesh/test_decimate.py::test_target_tris_by_bisection`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_decimate.py)
- [`tests/ops/mesh/test_decimate.py::test_open_surface_keeps_its_boundary`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_decimate.py)
- [`tests/ops/mesh/test_decimate.py::test_attributes_survive`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_decimate.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.decimate --format json`
