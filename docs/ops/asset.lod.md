# asset.lod

Levels of detail of a surface: one decimated copy per triangle ratio, with its deviation.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `surface`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SurfaceIn` | required | the surface or mesh. |
| `ratios` | `list[float]` | required | triangle-count ratios of the levels (1.0 keeps the input). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `levels` | table | table | one row per level: ratio, tris, hausdorff_mm |

## Interpretation

Produces models.lod0, models.lod1, ... Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a 20480-triangle sphere at ratios 1, 0.5, 0.25: ratio x 20480 triangles +- 1 %

```json
{
  "expect": {
    "levels[0].tris": [
      20480,
      0.01
    ],
    "levels[1].tris": [
      10240,
      0.01
    ],
    "levels[2].tris": [
      5120,
      0.01
    ]
  },
  "params": {
    "model": "fixture:icosphere:k=5,r_mm=10",
    "ratios": [
      1.0,
      0.5,
      0.25
    ]
  }
}
```

[Related operations](../capabilities.md#asset) · [Agent guide](../agent-guide.md) · `cadforai describe asset.lod --format json`
