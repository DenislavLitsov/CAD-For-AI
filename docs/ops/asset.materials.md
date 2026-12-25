# asset.materials

Assign named materials to label groups (faces) of a surface.

**Stable** · version 1.0.0

Accepted model kinds include mesh, surface, brep.
Output model kind is `surface`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SurfaceIn` | required | the surface or mesh. |
| `assign` | `dict[str, str]` | required | selector -> material name (faces or tags of the model). |
| `palette` | `dict \| None` | `null` | material name to CSS color, RGB(A) factors or a material object with a workspace texture. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `assigned` | table | table | assigned material names, indices and triangle counts |
| `materials` | count | scalar | materials in the model |
| `tris_assigned` | count | scalar | triangles that received a material |

## Interpretation

Use all to cover every face or pass disjoint named selections. Named colors include paint_red.
An optional palette accepts base_color, metallic, roughness and texture. UVs are required for an image.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_MISSING`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_KERNEL_MISMATCH`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_PATH_OUTSIDE`, `W_ESTIMATE`, `W_ATTRIBUTES_LOST`.

## Example 1

one material on the label group cube.top: a cube face is 2 triangles

Pass this object to the MCP tool `cad_call`. For `cadforai asset.materials --json -` send just `params` on stdin.

```json
{
  "op": "asset.materials",
  "params": {
    "assign": {
      "cube.top": "paint_red"
    },
    "model": "fixture:cube"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "assigned": {
      "cols": [
        "name",
        "material",
        "tris"
      ],
      "rows": [
        [
          "paint_red",
          0,
          2
        ]
      ]
    },
    "materials": 1,
    "tris_assigned": 2
  },
  "method": "analytic",
  "models": {
    "out": "cube-materials@v1"
  },
  "ok": true,
  "op": "asset.materials@1.0.0",
  "summary": "materials 1, tris_assigned 2"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `materials` | 1 | 0.0 |
| `tris_assigned` | 2 | 0.0 |

## Verification

- [`tests/ops/asset/test_assets.py::test_materials`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asset/test_assets.py)
- [`tests/ops/asset/test_assets.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asset/test_assets.py)

[Related operations](../capabilities.md#asset) · [Agent guide](../agent-guide.md) · `cadforai describe asset.materials --format json`
