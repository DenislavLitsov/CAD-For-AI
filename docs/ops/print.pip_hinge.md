# print.pip_hinge

Print-in-place hinge: 45 deg pins, stop, zones.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `origin_mm` | `tuple[float, float, float] mm` | required | axis point; z: height. |
| `axis` | `Dir3` | `"+x"` | horizontal. |
| `knuckles` | `list[dict]` | required | [{length_mm, part a\|b, start_mm?}]. |
| `pin_r_mm` | `float mm >0` | `2.0` | pin radius. |
| `fit_radial_mm` | `float mm >0 \| None` | `null` | pin gap. |
| `fit_face_mm` | `float mm >0 \| None` | `null` | face gap. |
| `fit_bridge_mm` | `float mm >0 \| None` | `null` | pin top gap. |
| `stop_deg` | `float deg \| None` | `null` | b lands on a. |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | fits, nozzle. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `knuckles` | count | scalar | knuckles built |
| `radial_gap_mm` | mm | scalar | pin-to-pocket gap square to the 45 deg facets (polygon-exact) |
| `face_gap_mm` | mm | scalar | smallest gap between an a and a b knuckle face |
| `min_gap_mm` | mm | scalar | smallest gap in the joint as printed, the stop face included |
| `range_min_deg` | deg | scalar | joint range start (the printed pose is 0) |
| `range_max_deg` | deg | scalar | joint range end; a stop holds on its own side only |
| `stop_z_mm` | mm | list | heights between which b lands on a's body at the stop: it must reach above the first |
| `knuckle_r_mm` | mm | scalar | knuckle radius (the axis height must be at least this) |
| `joint` | str | map | revolute joint for asm.create: name kind parent child origin_mm axis range_deg (narrow it to what the bodies allow) |

## Interpretation

p = (body - cut_p) + add_p; intents on out.
stop_deg > 0: a's body on +w = z x axis, above stop_z_mm; other way free.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

knuckles a b a of 8 mm (0..24) on the x axis 4 mm above the bed, generic fits, free turn

Pass this object to the MCP tool `cad_call`. For `cadforai print.pip_hinge --json -` send just `params` on stdin.

```json
{
  "op": "print.pip_hinge",
  "params": {
    "knuckles": [
      {
        "length_mm": 8,
        "part": "a"
      },
      {
        "length_mm": 8,
        "part": "b"
      },
      {
        "length_mm": 8,
        "part": "a"
      }
    ],
    "origin_mm": [
      0,
      0,
      4
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_deg": 0.01,
    "abs_mm": 1e-06
  },
  "data": {
    "face_gap_mm": 0.45,
    "joint": {
      "axis": [
        1,
        0,
        0
      ],
      "child": "b",
      "home_deg": 0,
      "kind": "revolute",
      "name": "pip_hinge1",
      "origin_mm": [
        0,
        0,
        4
      ],
      "parent": "a",
      "range_deg": [
        -180,
        180
      ]
    },
    "knuckle_r_mm": 3.801,
    "knuckles": 3,
    "min_gap_mm": 0.35,
    "radial_gap_mm": 0.35,
    "range_max_deg": 180,
    "range_min_deg": -180
  },
  "method": "exact_mesh",
  "models": {
    "add_a": "pip_hinge1-add_a@v1",
    "add_b": "pip_hinge1-add_b@v1",
    "cut_a": "pip_hinge1-cut_a@v1",
    "cut_b": "pip_hinge1-cut_b@v1",
    "out": "pip_hinge1@v1",
    "zone": "pip_hinge1-zone@v1"
  },
  "ok": true,
  "op": "print.pip_hinge@1.0.0",
  "summary": "hinge pip_hinge1: 3 knuckles r 3.80 mm, radial gap 0.35 mm, face gap 0.45 mm, free turn"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `radial_gap_mm` | 0.35 | 1e-09 |
| `face_gap_mm` | 0.45 | 1e-09 |

## Verification

- [`tests/ops/print/test_pip_hinge.py::test_bad_inputs`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_hinge.py)
- [`tests/ops/print/test_pip_hinge.py::test_radial_gap_at_13_angles`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_hinge.py)
- [`tests/ops/print/test_pip_hinge.py::test_stop_lands_at_stop_deg`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_hinge.py)
- [`tests/ops/print/test_pip_hinge.py::test_zone_holds_the_pins`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_hinge.py)
- [`tests/ops/print/test_pip_hinge.py::test_no_flat_downward_face_over_air`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_hinge.py)
- [`tests/ops/print/test_pip_hinge.py::test_intents_and_model_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_hinge.py)
- [`tests/ops/print/test_pip_hinge.py::test_pins_must_reach_their_b_knuckle`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_hinge.py)
- [`tests/ops/print/test_pip_gaps.py::test_the_gap_leaves_two_layers_of_the_printer_empty`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_gaps.py)
- [`tests/ops/print/test_pip_gaps.py::test_a_small_stop_reports_the_gap_that_is_really_there`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_gaps.py)
- [`tests/ops/print/test_pip_gaps.py::test_the_reply_tells_how_high_part_a_has_to_be`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_gaps.py)
- [`tests/ops/print/test_pip_gaps.py::test_a_stop_holds_on_one_side_only`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_gaps.py)
- [`tests/integration/test_moving_joints.py::test_the_hinge_of_the_guide_passes_its_own_checks`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_moving_joints.py)

[Related operations](../capabilities.md#print) · [Agent guide](../agent-guide.md) · `cadforai describe print.pip_hinge --format json`
