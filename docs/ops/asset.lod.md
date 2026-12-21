# asset.lod

Levels of detail of a surface: one decimated copy per triangle ratio, with its deviation.

**Stable** · version 1.0.0

Accepted model kinds include mesh, surface, brep.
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

Produces models.lod0, models.lod1 and so on in the order of the requested ratios.
Every level is measured against the original. Hausdorff distances are sampled estimates.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_MISSING`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_KERNEL_MISMATCH`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_PATH_OUTSIDE`, `W_ESTIMATE`, `W_ATTRIBUTES_LOST`.

## Example 1

a 20480-triangle sphere at ratios 1, 0.5, 0.25: ratio x 20480 triangles +- 1 %

Pass this object to the MCP tool `cad_call`. For `cadforai asset.lod --json -` send just `params` on stdin.

```json
{
  "op": "asset.lod",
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

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.26
  },
  "data": {
    "levels": {
      "cols": [
        "ratio",
        "tris",
        "hausdorff_mm",
        "role",
        "actual_ratio"
      ],
      "rows": [
        [
          1,
          20480,
          0,
          "lod0",
          1
        ],
        [
          0.5,
          10240,
          0.02,
          "lod1",
          0.5
        ],
        [
          0.25,
          5120,
          0.03,
          "lod2",
          0.25
        ]
      ]
    }
  },
  "method": "sampled",
  "models": {
    "lod0": "icosphere-lod0@v1",
    "lod1": "icosphere-lod1@v1",
    "lod2": "icosphere-lod2@v1"
  },
  "ok": true,
  "op": "asset.lod@1.0.0",
  "summary": "3 levels, 20480 input triangles"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `levels[0].tris` | 20480 | 204.8 |
| `levels[1].tris` | 10240 | 102.4 |
| `levels[2].tris` | 5120 | 51.2 |

## Verification

- [`tests/ops/asset/test_assets.py::test_lod`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asset/test_assets.py)
- [`tests/ops/asset/test_assets.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asset/test_assets.py)

[Related operations](../capabilities.md#asset) · [Agent guide](../agent-guide.md) · `cadforai describe asset.lod --format json`
