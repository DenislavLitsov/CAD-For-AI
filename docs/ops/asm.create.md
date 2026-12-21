# asm.create

Assemble named parts with fixed, rotating, sliding or multi-axis joints.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `asm`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `parts` | `dict[str, ModelRef]` | required | instance name to mesh or B-rep. Names start with a lowercase letter. |
| `joints` | `list[dict]` | `[]` | name, parent, child, origin_mm, axis and kind (fixed, revolute, prismatic, cylindrical, ball or planar). Single axes take range_deg/home_deg or range_mm/home_mm. |
| `placements` | `dict[str, list[list[float]]]` | `{}` | part to rigid 4x4 matrix at home in assembly coordinates. |
| `couplings` | `list[dict]` | `[]` | driver, driven, ratio and optional offset in the driven joint's unit. |
| `materials` | `dict[str, ProfileRef]` | `{}` | part to material profile for mass and bill of materials. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `parts` | count | scalar | part instances |
| `joints` | count | scalar | fixed and moving joints |
| `dof` | count | scalar | independent joint coordinates |

[Diagnostics](../errors.md) include `E_MODEL_INVALID`, `E_PARAM_RANGE`, `E_KERNEL_MISMATCH`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai asm.create --json -` send just `params` on stdin.

```json
{
  "op": "asm.create",
  "params": {
    "joints": [
      {
        "axis": "+y",
        "child": "lid",
        "kind": "revolute",
        "name": "hinge",
        "parent": "base",
        "range_deg": [
          0,
          90
        ]
      }
    ],
    "parts": {
      "base": "fixture:cube",
      "lid": "fixture:box"
    }
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-09
  },
  "data": {
    "dof": 1,
    "joints": 1,
    "parts": 2
  },
  "method": "analytic",
  "models": {
    "out": "create1@v1"
  },
  "ok": true,
  "op": "asm.create@1.0.0",
  "summary": "2 parts, 1 joints, 1 free"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `parts` | 2 | 0 |
| `joints` | 1 | 0 |
| `dof` | 1 | 0 |

## Verification

- [`tests/ops/asm/test_create.py::test_coupled_gear_and_rack`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_create.py)
- [`tests/ops/asm/test_create.py::test_saved_instances`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_create.py)

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.create --format json`
