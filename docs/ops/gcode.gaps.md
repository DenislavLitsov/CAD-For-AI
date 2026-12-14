# gcode.gaps

Bead gaps between the model's parts per layer, at widths from the extruded volume.

**Stable** · version 1.0.0

Accepted model kinds include toolpath, mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `toolpath` | `ToolpathIn` | required | the printed toolpath (gcode.read, slice.run or a .gcode path). |
| `model` | `MeshIn` | required | the model it was sliced from, with two or more bodies (print-in-place parts). |
| `min_gap_mm` | `float mm >=0` | `0.25` | least gap between the beads of two parts. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `min_bead_gap_mm` | mm | scalar | smallest edge-to-edge gap between beads of two parts |
| `at_layer` | count | scalar | layer (0-based) of that gap |
| `pairs` | table | table | per pair of bodies: a b min_gap_mm layer |
| `fused_pairs` | count | scalar | pairs of bodies whose beads touch or overlap |

## Interpretation

Beads belong to the body whose section is nearest; gap = segment distance - (w_a + w_b)/2 with w from
the extruded volume (a slicer's ;WIDTH can claim a gap the plastic closes). gap <= 0: fused.

[Diagnostics](../errors.md) include `E_TWIN_REGISTRATION`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_PARAM_RANGE`, `GCODE_FUSED`, `GCODE_GAP_NARROW`.

## Example 1

two cubes 0.5 mm apart, outer walls w/2 inside each: the beads are 0.5 mm apart edge to edge

Pass this object to the MCP tool `cad_call`. For `cadforai gcode.gaps --json -` send just `params` on stdin.

```json
{
  "op": "gcode.gaps",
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
        "gcode.min_bead_gap_mm",
        "pass",
        0.5,
        0.25,
        0.25
      ]
    ]
  },
  "data": {
    "at_layer": 0,
    "fused_pairs": 0,
    "min_bead_gap_mm": 0.5,
    "pairs": {
      "cols": [
        "a",
        "b",
        "min_gap_mm",
        "layer"
      ],
      "rows": [
        [
          "box_a",
          "box_b",
          0.5,
          0
        ]
      ]
    }
  },
  "method": "toolpath",
  "ok": true,
  "op": "gcode.gaps@1.0.0",
  "summary": "min bead gap 0.500 mm between box_a and box_b at layer 0; 0 fused pair(s) of 1",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `min_bead_gap_mm` | 0.5 | 0.0001 |
| `fused_pairs` | 0 | 0 |

## Verification

- [`tests/ops/gcode/test_gaps.py::test_gap_is_exact_from_volume_widths`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_gaps.py)
- [`tests/ops/gcode/test_gaps.py::test_widened_beads_fuse_and_nominal_pass`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_gaps.py)
- [`tests/ops/gcode/test_gaps.py::test_one_body_has_no_pairs`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_gaps.py)

[Related operations](../capabilities.md#gcode) · [Agent guide](../agent-guide.md) · `cadforai describe gcode.gaps --format json`
