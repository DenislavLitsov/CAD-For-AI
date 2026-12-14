# asset.uv_unwrap

Unwrap a surface into UV islands with bounded stretch.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `surface`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SurfaceIn` | required | the surface or mesh. |
| `max_stretch_ratio` | `float ratio` | `0.1` | largest allowed area stretch before an island is split. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `islands` | count | scalar | UV islands (charts) |
| `stretch_ratio` | ratio | scalar | largest relative area stretch of a triangle in UV space |

## Interpretation

Produces the model with u, v property channels. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

every face of a cube is planar: one undistorted island per face, 6 islands, stretch 0

```json
{
  "expect": {
    "islands": [
      6,
      0.0
    ],
    "stretch_ratio": [
      0.0,
      1e-09
    ]
  },
  "params": {
    "max_stretch_ratio": 0.1,
    "model": "fixture:cube"
  }
}
```

[Related operations](../capabilities.md#asset) · [Agent guide](../agent-guide.md) · `cadforai describe asset.uv_unwrap --format json`
