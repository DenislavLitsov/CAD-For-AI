# asset.texture_bake

Bake the colours of a source model into a texture on the target's UVs.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SurfaceIn` | required | the target with u, v property channels. |
| `source` | `ModelRef` | required | the model whose colours (or default colour) are baked. |
| `size_px` | `int` | `1024` | texture edge in pixels. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `coverage_ratio` | ratio | scalar | fraction of texels inside a UV island |
| `colors` | count | scalar | distinct colours in the baked texture |

## Interpretation

Returns files.texture (PNG). Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a constant-colour source baked on unit UVs: one colour, coverage in [0.9, 1.0]

```json
{
  "expect": {
    "colors": [
      1,
      0.0
    ],
    "coverage_ratio": [
      0.95,
      0.052631578947368425
    ]
  },
  "params": {
    "model": "fixture:uv_cube:size_mm=10",
    "size_px": 256,
    "source": "fixture:cube"
  }
}
```

[Related operations](../capabilities.md#asset) · [Agent guide](../agent-guide.md) · `cadforai describe asset.texture_bake --format json`
