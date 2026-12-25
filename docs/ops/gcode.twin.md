# gcode.twin

The as-printed twin: registration, per-layer fill, zone coverage, bead gaps and seams.

**Stable** · version 1.0.1

Accepted model kinds include toolpath, mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `toolpath` | `ToolpathIn` | required | the printed toolpath (gcode.read, slice.run or a .gcode path). |
| `model` | `MeshIn` | required | the model it was sliced from (intents name zones and no-seam faces). |
| `zones` | `intents \| list[str]` | `"intents"` | intents (the model's solid_zone intents; none: no zones), or zone specs as in gcode.coverage. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `registration_mm` | mm | scalar | print's offset from its placement (null: none recorded) |
| `wall_residual_mm` | mm | scalar | RMS of the outer walls from the model outline inset by w/2 |
| `extruded_vs_model_min_ratio` | ratio | scalar | gcode.fill min_ratio (judged layers, no reason) |
| `zones` | table | table | per zone: zone fill_min_ratio along_min_ratio bare_spot_max_mm layers |
| `min_bead_gap_mm` | mm | scalar | smallest bead gap between parts, 0 where one is printed on the other (null: none near, or they touch in the model) |
| `seams_on_tagged_faces` | count | scalar | seams on the faces of no_seam intents |

## Interpretation

One registration (E_TWIN_REGISTRATION over 0.05 mm), then gcode.fill (min ratio 0.95), gcode.coverage
per zone, gcode.gaps (0.25 mm) and gcode.seams (0.8 mm) on it; their checks and findings together.

[Diagnostics](../errors.md) include `E_TWIN_REGISTRATION`, `E_PARAM_RANGE`, `E_REF_NOT_FOUND`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `GCODE_LOW_FILL`, `GCODE_HIGH_FILL`, `GCODE_ZONE_FILL`, `GCODE_ZONE_ACROSS`, `GCODE_BARE_SPOT`, `GCODE_FUSED`, `GCODE_GAP_NARROW`, `GCODE_BODIES_TOUCH`, `GCODE_SEAM_ON_FACE`.

## Example 1

two cubes 0.5 mm apart printed where they were placed: beads 0.5 mm apart, no offset

Pass this object to the MCP tool `cad_call`. For `cadforai gcode.twin --json -` send just `params` on stdin.

```json
{
  "op": "gcode.twin",
  "params": {
    "model": "fixture:two_boxes:gap_mm=0.5",
    "toolpath": "fixture:gcode_joint:gap_mm=0.5"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.005,
    "abs_ratio": 0.001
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
        "gcode.wall_residual_mm",
        "pass",
        0,
        0.05,
        0.05
      ],
      [
        "gcode.extruded_vs_model_min_ratio",
        "pass",
        1.0081,
        0.95,
        0.0581
      ],
      [
        "gcode.min_bead_gap_mm",
        "pass",
        0.5,
        0.25,
        0.25
      ]
    ]
  },
  "data": {
    "extruded_vs_model_min_ratio": 1.0081,
    "min_bead_gap_mm": 0.5,
    "registration_mm": 0,
    "seams_on_tagged_faces": 0,
    "wall_residual_mm": 0,
    "zones": {
      "cols": [
        "zone",
        "fill_min_ratio",
        "along_min_ratio",
        "bare_spot_max_mm",
        "layers"
      ],
      "rows": []
    }
  },
  "method": "toolpath",
  "ok": true,
  "op": "gcode.twin@1.0.1",
  "summary": "offset 0.000 mm, walls 0.000 mm, fill 1.008, no zones, gap 0.500 mm, no no_seam faces (no intents)",
  "verdict": "pass",
  "warn": [
    {
      "code": "W_NO_INTENTS",
      "msg": "the model has no solid_zone intents: no zones measured (pass zones= to name some)"
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `min_bead_gap_mm` | 0.5 | 0.0001 |
| `registration_mm` | 0.0 | 1e-06 |

## Verification

- [`tests/ops/gcode/test_twin.py::test_twin_of_a_clean_box`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_twin.py)
- [`tests/ops/gcode/test_twin.py::test_no_solid_layers_is_incomplete`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_twin.py)
- [`tests/ops/gcode/test_twin.py::test_twin_with_zone_intent_gap_and_no_seam`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_twin.py)
- [`tests/ops/gcode/test_gaps.py::test_parts_printed_on_each_other_are_fused`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_gaps.py)
- [`tests/ops/gcode/test_twin.py::test_twin_raises_on_a_wrong_model`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_twin.py)
- [`tests/ops/gcode/test_twin.py::test_twin_without_placement_or_intents`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_twin.py)

[Related operations](../capabilities.md#gcode) · [Agent guide](../agent-guide.md) · `cadforai describe gcode.twin --format json`
