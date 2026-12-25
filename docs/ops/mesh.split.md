# mesh.split

Cut a mesh by a plane into above and below, or by a cutter mesh into inside and outside.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the mesh to cut (B-reps are tessellated). |
| `plane` | `PlaneSpec \| None` | `null` | xy, yz, xz, plane:z=5 or plane(<planar face>); above = the side the plane normal points to (plane:x and yz: +x; plane:z and xy: +z; plane:y and xz: -y, as the selectors define them). |
| `cutter` | `MeshIn \| None` | `null` | a closed mesh; inside = model n cutter, outside = model - cutter. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

Choose at most one of `plane`, `cutter`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volumes_mm3` | mm3 | list | volumes of the two sides: [above, below] or [inside, outside] |

## Interpretation

Returns models.above + models.below, or models.inside + models.outside. The new cut faces are named
<feature>.cut (cutter faces are renamed so; ~1, ~2 when the model has faces of that name), every other name
is kept. A tag whose faces are on one side only stays there. A side with nothing on it is E_GEOM_EMPTY (an
axis plane outside the model gets a retry through the model's middle).

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.split --json -` send just `params` on stdin.

```json
{
  "op": "mesh.split",
  "params": {
    "model": "fixture:cube",
    "plane": "plane:z=5"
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
    "volumes_mm3": [
      500,
      500
    ]
  },
  "method": "exact_mesh",
  "models": {
    "above": "cube-above@v1",
    "below": "cube-below@v1"
  },
  "ok": true,
  "op": "mesh.split@1.0.0",
  "summary": "volumes_mm3 (500, 500)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volumes_mm3[0]` | 500.0 | 1e-06 |

## Verification

- [`tests/ops/mesh/test_split.py::test_cube_at_mid_height`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_split.py)
- [`tests/ops/mesh/test_split.py::test_cutter_inside_outside`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_split.py)
- [`tests/ops/mesh/test_split.py::test_split_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_split.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.split --format json`
