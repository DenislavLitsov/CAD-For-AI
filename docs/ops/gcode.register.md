# gcode.register

Register a toolpath on its model: plate offset, turn and wall residual.

**Stable** · version 1.0.0

Accepted model kinds include toolpath, mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `toolpath` | `ToolpathIn` | required | the printed toolpath (gcode.read, slice.run or a .gcode path). |
| `model` | `MeshIn` | required | the model it was sliced from (its own frame, or as placed on the plate). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `offset_mm` | mm | vec2 | shift of the printed model centre against the reference (x, y) |
| `rotation_deg` | deg | scalar | turn of the print about the model centre (0: not observable) |
| `residual_mm` | mm | scalar | RMS of the outer walls from the outline inset by w/2 (nearest 95 %) |
| `transform` | factor | list | 4x4 toolpath (plate) -> model frame transform |
| `reference` | str | scalar | what offset_mm is measured against: plate_transform or model_frame |

## Interpretation

Plate transform (or identity, or boxes), FFT on the first layer, ICP of the outer walls onto the
outline inset by w/2. Offsets: the print against its placement (hidden plate offsets show); round
outlines: turn unknown (abs_deg 180). Twin ops raise over 0.05 mm.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_TWIN_REGISTRATION`, `E_PARAM_RANGE`.

## Example 1

a box printed 2 mm left of its recorded placement (a hidden plate offset)

Pass this object to the MCP tool `cad_call`. For `cadforai gcode.register --json -` send just `params` on stdin.

```json
{
  "op": "gcode.register",
  "params": {
    "model": "fixture:box:x_mm=20,y_mm=20,z_mm=2",
    "toolpath": "fixture:gcode_box:shift_x_mm=-2"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_deg": 0.01,
    "abs_mm": 0.005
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
        "gcode.residual_mm",
        "pass",
        0,
        0.05,
        0.05
      ]
    ]
  },
  "data": {
    "offset_mm": [
      -2,
      0
    ],
    "reference": "plate_transform",
    "residual_mm": 0,
    "rotation_deg": 0,
    "transform": [
      [
        1,
        0,
        0,
        -108
      ],
      [
        0,
        1,
        0,
        -110
      ],
      [
        0,
        0,
        1,
        0
      ],
      [
        0,
        0,
        0,
        1
      ]
    ]
  },
  "method": "toolpath",
  "ok": true,
  "op": "gcode.register@1.0.0",
  "summary": "offset (-2.000, 0.000) mm, turn 0.00 deg from the recorded placement; walls 0.000 mm",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `offset_mm[0]` | -2.0 | 0.02 |
| `rotation_deg` | 0.0 | 0.01 |

## Verification

- [`tests/ops/gcode/test_register.py::test_minus_two_mm_x_shift_within_002`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_register.py)
- [`tests/ops/gcode/test_register.py::test_turned_print_is_recovered`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_register.py)
- [`tests/ops/gcode/test_register.py::test_model_given_in_plate_frame`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_register.py)
- [`tests/ops/gcode/test_register.py::test_wrong_model_fails_the_residual_check`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_register.py)
- [`tests/ops/gcode/test_register.py::test_tilted_placement_is_refused`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_register.py)
- [`tests/ops/gcode/test_register.py::test_round_outline_turn_is_not_observable`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_register.py)

[Related operations](../capabilities.md#gcode) · [Agent guide](../agent-guide.md) · `cadforai describe gcode.register --format json`
