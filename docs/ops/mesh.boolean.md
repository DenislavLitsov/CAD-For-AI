# mesh.boolean

Union, cut or intersect meshes; the labels and names of every operand survive.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `a` | `MeshIn` | required | the first operand (B-reps are tessellated). |
| `b` | `MeshIn \| list[MeshIn]` | required | the second operand, or a list (cut subtracts them all). |
| `op` | `union\|cut\|intersect` | required | union, cut (a minus b) or intersect. |
| `expect_bodies` | `int \| None` | `null` | the body count required (else E_GEOM_BODIES). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the next version of a; for op=intersect the name of a with -boolean added) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the result |
| `bodies` | count | scalar | disconnected bodies of the result |
| `slivers_removed` | count | scalar | bodies below 0.001 mm3 dropped by the guards (W_SLIVERS_REMOVED) |

## Interpretation

Bodies below 0.001 mm3 are removed (W_SLIVERS_REMOVED). A name held by several operands becomes pieces
<name>~1, ~2 (centroid x, y, z), and a tag stays on the piece it was put on; pass feature= per operand to
keep names apart.

[Diagnostics](../errors.md) include `E_GEOM_BODIES`, `E_GEOM_EMPTY`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.boolean --json -` send just `params` on stdin.

```json
{
  "op": "mesh.boolean",
  "params": {
    "a": "fixture:cube",
    "b": "fixture:cylinder:r_mm=3,h_mm=20,segments=64",
    "op": "cut"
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
    "bodies": 1,
    "slivers_removed": 0,
    "volume_mm3": 717.71
  },
  "method": "exact_mesh",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "mesh.boolean@1.0.0",
  "summary": "volume_mm3 717.71, bodies 1, slivers_removed 0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 717.7106358508654 | 1e-06 |

## Verification

- [`tests/ops/mesh/test_boolean.py::test_cube_minus_labelled_sphere_matches_independent_volume`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_boolean.py)
- [`tests/ops/mesh/test_boolean.py::test_union_and_intersect_of_boxes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_boolean.py)
- [`tests/ops/mesh/test_boolean.py::test_sliver_removed_and_counted`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_boolean.py)
- [`tests/ops/mesh/test_boolean.py::test_expect_bodies_guard`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_boolean.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.boolean --format json`
