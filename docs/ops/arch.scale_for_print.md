# arch.scale_for_print

Scale a building model for printing and thicken walls that end up too thin.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep, asm.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn \| AsmIn` | required | a building solid or assembly in millimetres. |
| `scale_ratio` | `float ratio` | required | model scale (0.01 for 1:100). |
| `min_wall_mm` | `float mm >0` | required | thinnest printable wall after scaling. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the name of model with -scale_for_print added) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the print model |
| `bodies` | count | scalar | final bodies |
| `parts` | table | table | component, scaled and adjusted wall, changed count and method |
| `thickened_walls` | count | scalar | walls thickened to min_wall_mm after scaling |
| `min_wall_mm` | mm | scalar | thinnest wall of the scaled model |

## Interpretation

Known walls are rebuilt around the original centerline. Thin component extents grow about their centers.
Internal features may require dilation. Inspect parts and recheck openings after scaling. Minimum wall is sampled.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_KERNEL_MISMATCH`, `E_MODEL_INVALID`, `E_GEOM_OP_FAILED`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `W_ESTIMATE`, `W_NAMES_RESET`.

## Example 1

a 200 mm wall at 1:100 is 200 x 0.01 = 2.0 mm, thickened to the 2.4 mm minimum

Pass this object to the MCP tool `cad_call`. For `cadforai arch.scale_for_print --json -` send just `params` on stdin.

```json
{
  "op": "arch.scale_for_print",
  "params": {
    "min_wall_mm": 2.4,
    "model": "fixture:box:x_mm=5000,y_mm=200,z_mm=2500",
    "scale_ratio": 0.01
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.001
  },
  "checks": {
    "cols": [
      "id",
      "status",
      "value",
      "limit",
      "margin"
    ],
    "rows": [
      [
        "arch.min_wall_mm",
        "near",
        2.4,
        2.4,
        0
      ]
    ]
  },
  "data": {
    "bodies": 1,
    "min_wall_mm": 2.4,
    "parts": {
      "cols": [
        "part",
        "scaled_mm",
        "adjusted_mm",
        "thickened",
        "method"
      ],
      "rows": [
        [
          "model",
          2,
          2.4,
          1,
          "section"
        ]
      ]
    },
    "thickened_walls": 1,
    "volume_mm3": 3000
  },
  "method": "sampled",
  "models": {
    "out": "box-scale_for_print@v1"
  },
  "ok": true,
  "op": "arch.scale_for_print@1.0.0",
  "summary": "1 parts, sampled minimum wall 2.4 mm",
  "verdict": "warn",
  "warn": [
    {
      "code": "W_NAMES_RESET",
      "msg": "thickening can change faces. Reselect targets on the new print model."
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `thickened_walls` | 1 | 0.0 |
| `min_wall_mm` | 2.4 | 2.4e-06 |

## Verification

- [`tests/ops/arch/test_building.py::test_scale_for_print`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/arch/test_building.py)
- [`tests/ops/arch/test_building.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/arch/test_building.py)

[Related operations](../capabilities.md#arch) · [Agent guide](../agent-guide.md) · `cadforai describe arch.scale_for_print --format json`
