# asset.texture_bake

Bake the colours of a source model into a texture on the target's UVs.

**Stable** · version 1.0.0

Accepted model kinds include mesh, surface, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SurfaceIn` | required | the target with u, v property channels. |
| `source` | `ModelRef` | required | the model whose colours (or default colour) are baked. |
| `size_px` | `int` | `1024` | texture edge in pixels. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `transfer_mm` | mm | scalar | maximum distance to a sampled source point, null for uniform color |
| `overlapping_texels` | count | scalar | pixels in overlapping triangle interiors |
| `ignored_tris` | count | scalar | degenerate texture triangles |
| `coverage_ratio` | ratio | scalar | fraction of texels inside a UV island |
| `colors` | count | scalar | distinct colours in the baked texture |

## Interpretation

Samples nearest source triangles in model coordinates and returns files.texture as an RGBA PNG.
Outside texels are transparent. With stacked UVs the first triangle wins. Check overlapping_texels.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_MISSING`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_KERNEL_MISMATCH`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_PATH_OUTSIDE`, `W_ESTIMATE`, `W_ATTRIBUTES_LOST`.

## Example 1

Every pixel centre lies inside a square UV face. A uniform source gives one color.

Pass this object to the MCP tool `cad_call`. For `cadforai asset.texture_bake --json -` send just `params` on stdin.

```json
{
  "op": "asset.texture_bake",
  "params": {
    "model": "fixture:uv_cube:size_mm=10",
    "size_px": 256,
    "source": "fixture:cube"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "pixel_ratio": 0.00390625
  },
  "data": {
    "colors": 1,
    "coverage_ratio": 1,
    "ignored_tris": 0,
    "overlapping_texels": 65280,
    "transfer_mm": null
  },
  "files": {
    "texture": ".cadforai/out/r-<id>-baked.png"
  },
  "method": "sampled",
  "ok": true,
  "op": "asset.texture_bake@1.0.0",
  "summary": "coverage_ratio 1, colors 1, overlapping_texels 65280"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `colors` | 1 | 0 |
| `coverage_ratio` | 1.0 | 0 |

## Verification

- [`tests/ops/asset/test_assets.py::test_texture_bake`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asset/test_assets.py)
- [`tests/ops/asset/test_assets.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asset/test_assets.py)

[Related operations](../capabilities.md#asset) · [Agent guide](../agent-guide.md) · `cadforai describe asset.texture_bake --format json`
