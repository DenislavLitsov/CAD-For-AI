# mesh.pattern

Linear or polar copies of a mesh, united into one model.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the mesh to copy (copy 0 stays in place; B-reps are tessellated). |
| `linear` | `dict \| None` | `null` | {"n": copies, "step_mm": spacing, "dir": "+x" or [x, y, z]} (as part.pattern). |
| `polar` | `dict \| None` | `null` | {"n": copies, "angle_deg": step between copies (default 360/n), "axis": "+z", "center_mm": [x, y, z]}. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

Choose at most one of `linear`, `polar`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `copies` | count | scalar | copies placed (the original is copy 0) |
| `volume_mm3` | mm3 | scalar | volume of the united copies |
| `bodies` | count | scalar | disconnected bodies of the result |

## Interpretation

Copy 0 keeps its names, tags and intents; faces of copy k >= 1 are <feature>.<role>[<key>,k] (2.6:
pat.side[+x,2]), with their own feature first in the key when the model has several (pat.top[boss,1]).
Overlapping copies merge (manifold3d union); separate ones stay separate bodies.

[Diagnostics](../errors.md) include `E_PARAM_CONFLICT`, `E_TOO_LARGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.pattern --json -` send just `params` on stdin.

```json
{
  "op": "mesh.pattern",
  "params": {
    "linear": {
      "dir": "+x",
      "n": 3,
      "step_mm": 15
    },
    "model": "fixture:cube"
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
    "bodies": 3,
    "copies": 3,
    "volume_mm3": 3000
  },
  "method": "exact_mesh",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "mesh.pattern@1.0.0",
  "summary": "copies 3, volume_mm3 3000, bodies 3"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 3000.0 | 1e-06 |
| `copies` | 3 | 0 |

## Verification

- [`tests/ops/mesh/test_pattern.py::test_linear_copies_and_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_pattern.py)
- [`tests/ops/mesh/test_pattern.py::test_polar_copies_overlap`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_pattern.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.pattern --format json`
