# asset.uv_unwrap

Unwrap a surface into UV islands with bounded stretch.

**Stable** · version 1.0.0

Accepted model kinds include mesh, surface, brep.
Output model kind is `surface`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SurfaceIn` | required | the surface or mesh. |
| `max_stretch_ratio` | `float ratio` | `0.1` | largest allowed area stretch before an island is split. |
| `padding_ratio` | `float ratio` | `0.002` | island margin relative to the square root of surface area. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `coverage_ratio` | ratio | scalar | UV area fraction |
| `atlas_scale_mm` | mm | scalar | unscaled atlas side |
| `padding_ratio` | ratio | scalar | actual edge margin after normalization |
| `islands` | count | scalar | UV islands (charts) |
| `stretch_ratio` | ratio | scalar | largest relative area stretch of a triangle in UV space |

## Interpretation

Produces per-corner u and v channels. Each island is scaled to preserve area before packing.
Stretch is the maximum relative change of triangle area within its island. Check coverage_ratio.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_MISSING`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_KERNEL_MISMATCH`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_PATH_OUTSIDE`, `W_ESTIMATE`, `W_ATTRIBUTES_LOST`.

## Example 1

every face of a cube is planar: one undistorted island per face, 6 islands, stretch 0

Pass this object to the MCP tool `cad_call`. For `cadforai asset.uv_unwrap --json -` send just `params` on stdin.

```json
{
  "op": "asset.uv_unwrap",
  "params": {
    "max_stretch_ratio": 0.1,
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
    "atlas_scale_mm": 30.294,
    "coverage_ratio": 0.6538,
    "islands": 6,
    "padding_ratio": 0.001617,
    "stretch_ratio": 0
  },
  "method": "analytic",
  "models": {
    "out": "cube-uv_unwrap@v1"
  },
  "ok": true,
  "op": "asset.uv_unwrap@1.0.0",
  "summary": "islands 6, stretch_ratio 0, coverage_ratio 0.6538"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `islands` | 6 | 0.0 |
| `stretch_ratio` | 0.0 | 1e-09 |

## Verification

- [`tests/ops/asset/test_assets.py::test_uv_unwrap`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asset/test_assets.py)
- [`tests/ops/asset/test_assets.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asset/test_assets.py)

[Related operations](../capabilities.md#asset) · [Agent guide](../agent-guide.md) · `cadforai describe asset.uv_unwrap --format json`
