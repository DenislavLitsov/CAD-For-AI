# asm.solve

Solve the joint angles of a closed linkage.

**Stable** · version 1.0.0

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
| `pose` | factor | map | independent pose keys for replay in degrees or mm |

## Interpretation

Drive free coordinates with angle_deg or distance_mm. Replay pose with asm.pose.
For parallel revolutes, open and crossed choose opposite sides of the ordered line of pivots.
Local Jacobian rank estimates remaining freedom. A bounded search may miss other solutions.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_GEOM_OP_FAILED`, `E_TOO_LARGE`, `E_UNIT_DIMENSION`.

## Example 1

d = hypot(120, 40), rocker angle = atan2(40, -120) - acos((d^2 + 80^2 - 100^2)/(2 d 80))

Pass this object to the MCP tool `cad_call`. For `cadforai asm.solve --json -` send just `params` on stdin.

```json
{
  "op": "asm.solve",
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

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
  },
  "data": {
    "angles": {
      "cols": [
        "joint",
        "angle_deg"
      ],
      "rows": [
        [
          "crank",
          90
        ],
        [
          "coupler",
          -69.22
        ],
        [
          "rocker",
          109.35
        ]
      ]
    },
    "dof": 0,
    "pose": {
      "coupler": -69.21804841649,
      "crank": 90,
      "rocker": 109.349407845944
    },
    "residual_mm": 0
  },
  "method": "least_squares",
  "ok": true,
  "op": "asm.solve@1.0.0",
  "summary": "residual_mm 0, dof 0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `angles[2].joint` | rocker | 0 |
| `angles[2].angle_deg` | 109.349407845944 | 0.00109349407845944 |
| `residual_mm` | 0 | 0.001 |

## Verification

- [`tests/ops/asm/test_mechanisms.py::test_solve`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_mechanisms.py)
- [`tests/ops/asm/test_mechanisms.py::test_mobility`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_mechanisms.py)
- [`tests/ops/asm/test_mechanisms.py::test_no_closure`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_mechanisms.py)

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.solve --format json`
