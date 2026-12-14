# asm.solve

Solve the joint angles of a closed linkage (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Accepted model kinds include asm.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `asm` | `AsmIn` | required | open joint tree. |
| `constraints` | `list[dict]` | required | fix a joint with joint and angle_deg, or close a loop with coincident (two part names), points_mm (two points in the home assembly frame) and branch (open or crossed). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `residual_mm` | mm | scalar | largest remaining closure error |
| `dof` | count | scalar | degrees of freedom left after applying the constraints |
| `angles` | table | table | joint and angle_deg in assembly joint order |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

d = hypot(120, 40), rocker angle = atan2(40, -120) - acos((d^2 + 80^2 - 100^2)/(2 d 80))

```json
{
  "expect": {
    "angles[2].angle_deg": [
      109.349407845944,
      1e-05
    ],
    "angles[2].joint": [
      "rocker",
      0
    ],
    "residual_mm": [
      0,
      0.001
    ]
  },
  "params": {
    "asm": "fixture:asm_four_bar",
    "constraints": [
      {
        "angle_deg": 90,
        "joint": "crank"
      },
      {
        "branch": "open",
        "coincident": [
          "coupler",
          "rocker"
        ],
        "points_mm": [
          [
            140,
            0,
            0
          ],
          [
            200,
            0,
            0
          ]
        ]
      }
    ]
  }
}
```

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.solve --format json`
