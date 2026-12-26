# mesh.repair

Repair a surface into a closed mesh: weld, drop duplicates, fill holes, orient.

**Stable** · version 1.0.0

Accepted model kinds include surface, mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SurfaceIn` | required | a surface, mesh or brep. |
| `max_hole_mm` | `float mm >0 \| None` | `null` | holes wider than this stay open (and the repair fails); default: fill all. |
| `voxel_fallback` | `bool` | `true` | rebuild by voxels when the triangles stay non-manifold (UVs lost: W_ATTRIBUTES_LOST). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `holes_filled` | count | scalar | boundary loops closed |
| `faces_removed` | count | scalar | degenerate triangles dropped (repeated vertex or zero area) |
| `duplicates_removed` | count | scalar | repeated triangles dropped (same three vertices) |
| `flipped` | count | scalar | triangles turned to make the orientation consistent and outward |
| `volume_delta_pct` | pct | scalar | voxel fallback: volume change against the input's closed part (0 without it; null: no closed part) |
| `watertight` | bool | scalar | the result is a closed manifold mesh |
| `voxel_remeshed` | bool | scalar | the voxel fallback rebuilt the surface |

## Interpretation

A closed mesh keeps its triangles. Bodies that are inside out are turned round, those that overlap are united, and
copies are dropped, with W_BODIES_FAULTY; cavities and bodies that only touch stay. Fills are named
<feature>.fill and take their neighbours' material and UVs; other names are kept.

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_GEOM_EMPTY`, `W_ATTRIBUTES_LOST`, `W_BODIES_FAULTY`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.repair --json -` send just `params` on stdin.

```json
{
  "op": "mesh.repair",
  "params": {
    "model": "fixture:mesh_open_cube"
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
    "duplicates_removed": 0,
    "faces_removed": 0,
    "flipped": 0,
    "holes_filled": 1,
    "volume_delta_pct": 0,
    "voxel_remeshed": false,
    "watertight": true
  },
  "method": "exact_mesh",
  "models": {
    "out": "mesh_open_cube@v1"
  },
  "ok": true,
  "op": "mesh.repair@1.0.0",
  "summary": "holes_filled 1, duplicates_removed 0, watertight True"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `holes_filled` | 1 | 0 |
| `duplicates_removed` | 0 | 0 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.repair --json -` send just `params` on stdin.

```json
{
  "op": "mesh.repair",
  "params": {
    "model": "fixture:mesh_open_cube:missing_tris=0,dup_tris=2"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `duplicates_removed` | 2 | 0 |

## Verification

- [`tests/ops/mesh/test_repair.py::test_cube_missing_a_face_closes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_repair.py)
- [`tests/ops/mesh/test_repair.py::test_duplicates_and_flips`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_repair.py)
- [`tests/ops/mesh/test_repair.py::test_stl_cube_with_a_duplicated_face`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_repair.py)
- [`tests/ops/mesh/test_repair.py::test_nested_shell_stays_a_cavity`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_repair.py)
- [`tests/ops/mesh/test_repair.py::test_a_body_that_sticks_in_another_one_is_no_cavity`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_repair.py)
- [`tests/ops/mesh/test_repair.py::test_a_good_closed_mesh_keeps_its_triangles`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_repair.py)
- [`tests/ops/mesh/test_repair.py::test_textured_hole_keeps_uv_and_materials`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_repair.py)
- [`tests/ops/mesh/test_repair.py::test_voxel_fallback_warns`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_repair.py)
- [`tests/ops/mesh/test_repair.py::test_max_hole_negative_control`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_repair.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.repair --format json`
