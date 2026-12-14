# mesh.bodies

List a mesh's bodies, split them into models, keep the largest or drop small ones.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the mesh (B-reps are tessellated). |
| `action` | `list\|split\|keep_largest\|drop_small` | `"list"` | list (no model), split (models.part0, part1, ... saved as <base>-part<k>; at most 20 bodies), keep_largest (models.out; ties: the first in body order) or drop_small (models.out without the bodies below min_volume_mm3). |
| `min_volume_mm3` | `float mm3` | `0.01` | drop_small keeps bodies of at least this volume. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `bodies` | table | table | id volume_mm3 bbox_min_mm bbox_max_mm per body (kernel body order) |
| `count` | count | scalar | bodies of the input |
| `kept` | count | scalar | bodies in the result |
| `kept_ids` | count | list | ids (bodies table) of the bodies in the result |

## Interpretation

Bodies follow the kernel's one body order (bbox min corner x, then y, then z; then max corner; then
volume), the order kernel.select's bodies(...) and voxel regions use. Kept bodies are joined exactly
(no boolean, so none is dropped as a sliver).

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_TOO_LARGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.bodies --json -` send just `params` on stdin.

```json
{
  "op": "mesh.bodies",
  "params": {
    "action": "list",
    "model": "fixture:two_boxes"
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
    "bodies": [
      {
        "bbox_max_mm": [
          -0.25,
          5,
          10
        ],
        "bbox_min_mm": [
          -10.25,
          -5,
          0
        ],
        "id": 0,
        "volume_mm3": 1000
      },
      {
        "bbox_max_mm": [
          10.25,
          5,
          10
        ],
        "bbox_min_mm": [
          0.25,
          -5,
          0
        ],
        "id": 1,
        "volume_mm3": 1000
      }
    ],
    "count": 2,
    "kept": 2,
    "kept_ids": [
      0,
      1
    ]
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "mesh.bodies@1.0.0",
  "summary": "count 2, kept 2, kept_ids (0, 1)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `count` | 2 | 0 |

## Verification

- [`tests/ops/mesh/test_bodies.py::test_list_and_split`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_bodies.py)
- [`tests/ops/mesh/test_bodies.py::test_drop_small_removes_a_sliver`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_bodies.py)
- [`tests/ops/mesh/test_bodies.py::test_keep_largest`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_bodies.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.bodies --format json`
