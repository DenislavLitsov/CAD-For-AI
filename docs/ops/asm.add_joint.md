# asm.add_joint

Attach a free child with a cylindrical, ball or planar joint (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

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
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `dof` | count | scalar | degrees of freedom of the new joint |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a ball joint fixes the common point and leaves three independent rotations

```json
{
  "expect": {
    "dof": [
      3,
      0
    ]
  },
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

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.add_joint --format json`
