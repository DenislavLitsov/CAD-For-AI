# part.boolean

Union, cut or intersection of exact solids; every operand's face names carry over.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `a` | `BrepIn` | required | the first solid (cut: the one material is removed from). |
| `b` | `BrepIn \| list[BrepIn]` | required | the second solid, or a list of solids (cut and union use them all at once, intersect one by one). |
| `op` | `union\|cut\|intersect` | required | union, cut or intersect. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the next version of a; for op=intersect the name of a with -boolean added) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the result |
| `bodies` | count | scalar | solids in the result |

## Interpretation

Faces keep the names they had in a or b. Several faces of one name are numbered ~1, ~2 (centroid x, y, z),
and a tag stays on the face it was put on. A cut that splits a into pieces warns W_BODIES_CHANGED; one that
changes no volume warns W_PART_NO_EFFECT.

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_KERNEL_MISMATCH`, `W_PART_NO_EFFECT`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.boolean --json -` send just `params` on stdin.

```json
{
  "op": "part.boolean",
  "params": {
    "a": "fixture:box:kernel=brep",
    "b": "fixture:cylinder:kernel=brep,r_mm=2,h_mm=40",
    "op": "cut"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-06
  },
  "data": {
    "bodies": 1,
    "volume_mm3": 5623.01
  },
  "method": "exact_brep",
  "models": {
    "out": "box@v1"
  },
  "ok": true,
  "op": "part.boolean@1.0.0",
  "summary": "volume_mm3 5623.01, bodies 1"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 5623.008881 | 0.001 |

## Verification

- [`tests/ops/part/test_boolean.py::test_cut_union_intersect_volumes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_boolean.py)
- [`tests/ops/part/test_boolean.py::test_names_of_both_operands_survive`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_boolean.py)
- [`tests/ops/part/test_boolean.py::test_list_of_tools_and_split_bodies`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_boolean.py)
- [`tests/ops/part/test_boolean.py::test_disjoint_intersection_and_mesh_input_fail`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_boolean.py)
- [`tests/ops/part/test_boolean.py::test_a_cut_that_misses_warns`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_boolean.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.boolean --format json`
