# asm.pose

Move assembly joints and report each part's placement.

**Stable** · version 1.0.0

Accepted model kinds include asm.
Output model kind is `any`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `asm` | `AsmIn` | required | an assembly. |
| `pose` | `dict[str, float \| str]` | required | free joints and absolute values in deg or mm, e.g. {"hinge": "30deg"}. |
| `merge` | `bool` | `false` | union the placed solids into a mesh, tessellating B-reps. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the name of asm with -pose added) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `transforms` | table | table | part, translation_mm and extrinsic xyz rotation_deg |

## Interpretation

Omitted joints start at home. The new assembly opens in this pose and remains movable.
To place each part, rotate about fixed x, y, z axes in order and then translate.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_UNIT_DIMENSION`, `E_MODEL_INVALID`, `W_AUTO_TESSELLATED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai asm.pose --json -` send just `params` on stdin.

```json
{
  "op": "asm.pose",
  "params": {
    "asm": "fixture:asm_hinge",
    "pose": {
      "hinge": "90deg"
    }
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_deg": 1e-09,
    "abs_mm": 1e-09
  },
  "data": {
    "transforms": {
      "cols": [
        "part",
        "translation_mm",
        "rotation_deg"
      ],
      "rows": [
        [
          "base",
          [
            0,
            0,
            0
          ],
          [
            0,
            0,
            0
          ]
        ],
        [
          "lid",
          [
            -20,
            0,
            30
          ],
          [
            0,
            -90,
            0
          ]
        ]
      ]
    }
  },
  "method": "analytic",
  "models": {
    "out": "asm_hinge-pose@v1"
  },
  "ok": true,
  "op": "asm.pose@1.0.0",
  "summary": "2 parts placed"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `transforms[1].translation_mm[2]` | 30 | 1e-08 |
| `transforms[1].rotation_deg[1]` | -90 | 1e-08 |

## Verification

- [`tests/ops/asm/test_pose.py::test_hinge_pose`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_pose.py)
- [`tests/ops/asm/test_pose.py::test_repose_coupled_tree`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_pose.py)
- [`tests/ops/asm/test_pose.py::test_merge_overlapping_parts`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_pose.py)

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.pose --format json`
