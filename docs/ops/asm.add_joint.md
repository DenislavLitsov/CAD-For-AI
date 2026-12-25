# asm.add_joint

Attach a free child with a cylindrical, ball or planar joint.

**Stable** · version 1.0.0

Accepted model kinds include asm.
Output model kind is `asm`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `asm` | `AsmIn` | required | assembly to extend. |
| `name` | `str` | required | new joint name. Ball joints take pose keys <name>.rx, <name>.ry and <name>.rz. |
| `kind` | `cylindrical\|ball\|planar` | required | cylindrical (slide and turn), ball (three rotations) or planar (two slides and a turn). |
| `parent` | `str` | required | reference part. |
| `child` | `str` | required | part without an incoming joint. |
| `origin_mm` | `tuple[float, float, float] mm` | required | joint origin in the home assembly frame. |
| `axis` | `Dir3` | `"+z"` | cylinder axis, ball reference axis or plane normal. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the next version of asm) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `dof` | count | scalar | degrees of freedom of the new joint |
| `coordinates` | table | table | independent key, unit and axis |

## Interpretation

Pose keys follow the joint name. Cylindrical uses .z and .rz, planar .x .y .rz, ball .rx .ry .rz.
Use mm for slides and degrees for rotations. See coordinates for each local axis in the home frame.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_REF_NOT_FOUND`.

## Example 1

a ball joint fixes the common point and leaves three independent rotations

Pass this object to the MCP tool `cad_call`. For `cadforai asm.add_joint --json -` send just `params` on stdin.

```json
{
  "op": "asm.add_joint",
  "params": {
    "asm": "fixture:asm_free_lid",
    "child": "lid",
    "kind": "ball",
    "name": "pivot",
    "origin_mm": [
      0,
      0,
      10
    ],
    "parent": "base"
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
    "coordinates": {
      "cols": [
        "key",
        "unit",
        "axis"
      ],
      "rows": [
        [
          "pivot.rx",
          "deg",
          [
            1,
            0,
            0
          ]
        ],
        [
          "pivot.ry",
          "deg",
          [
            0,
            1,
            0
          ]
        ],
        [
          "pivot.rz",
          "deg",
          [
            0,
            0,
            1
          ]
        ]
      ]
    },
    "dof": 3
  },
  "method": "analytic",
  "models": {
    "out": "asm_free_lid@v1"
  },
  "ok": true,
  "op": "asm.add_joint@1.0.0",
  "summary": "dof 3"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `dof` | 3 | 0 |

## Verification

- [`tests/ops/asm/test_mechanisms.py::test_compound`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_mechanisms.py)
- [`tests/ops/asm/test_mechanisms.py::test_rebase`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_mechanisms.py)
- [`tests/ops/asm/test_mechanisms.py::test_attach_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_mechanisms.py)

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.add_joint --format json`
