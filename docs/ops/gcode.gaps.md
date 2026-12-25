# gcode.gaps

Bead gaps between the model's parts, in a layer and from layer to layer.

**Stable** · version 1.0.0

Accepted model kinds include toolpath, mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `toolpath` | `ToolpathIn` | required | the printed toolpath (gcode.read, slice.run or a .gcode path). |
| `model` | `MeshIn` | required | the model it was sliced from, with two or more bodies (print-in-place parts). |
| `min_gap_mm` | `float mm >=0` | `0.25` | least gap between the beads of two parts in a layer. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `min_bead_gap_mm` | mm | scalar | smallest edge-to-edge gap between beads of two parts, 0 where one is printed on the other |
| `at_layer` | count | scalar | layer (0-based) of that gap |
| `pairs` | table | table | per pair: a b min_gap_mm layer empty_layers (in height, where one lies above the other); null: they touch in the model |
| `fused_pairs` | count | scalar | pairs whose beads touch, overlap or lie on each other; without the touching_pairs |
| `touching_pairs` | count | scalar | pairs of bodies that touch or overlap in the model itself: they print as one part |

## Interpretation

Beads belong to the body whose section is nearest; gap = segment distance - (w_a + w_b)/2 with w from
the extruded volume (a slicer's ;WIDTH can claim a gap the plastic closes). gap <= 0: fused. Parts
above each other need an empty layer: a gap in height under one layer can vanish in the slice.
Bodies that touch in the model itself are one part, with a warning. Parts that should move need both
fused_pairs and touching_pairs at 0.

[Diagnostics](../errors.md) include `E_TWIN_REGISTRATION`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_PARAM_RANGE`, `GCODE_FUSED`, `GCODE_GAP_NARROW`, `GCODE_BODIES_TOUCH`.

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
        "layer",
        "empty_layers"
      ],
      "rows": [
        [
          "box_a",
          "box_b",
          0.5,
          0,
          null
        ]
      ]
    },
    "touching_pairs": 0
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
- [`tests/ops/gcode/test_gaps.py::test_parts_printed_on_each_other_are_fused`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_gaps.py)
- [`tests/ops/gcode/test_gaps.py::test_empty_layers_between_stacked_parts`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_gaps.py)
- [`tests/ops/gcode/test_gaps.py::test_bodies_that_touch_in_the_model_are_one_part`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_gaps.py)
- [`tests/ops/gcode/test_gaps.py::test_a_pin_that_touches_its_ring`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_gaps.py)

[Related operations](../capabilities.md#gcode) · [Agent guide](../agent-guide.md) · `cadforai describe gcode.gaps --format json`
