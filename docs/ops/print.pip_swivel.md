# print.pip_swivel

Print-in-place swivel: a headed pin of part b in a ring of part a; b turns about z.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `at_mm` | `tuple[float, float, float] mm` | required | axis foot (x, y) and base z. |
| `heading_deg` | `float deg` | `0` | direction from the axis to part b. |
| `scale` | `float` | `1.0` | size factor (neck radius 2.5 x scale); fits stay. |
| `fit_radial_mm` | `float mm >0 \| None` | `null` | gap round pin and ring. |
| `fit_face_mm` | `float mm >0 \| None` | `null` | gap beside the tongue. |
| `stop_deg` | `float deg \| None` | `null` | swing each way until the bodies meet (30). |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | fits, nozzle, layer. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `neck_r_mm` | mm | scalar | radius of the narrow shaft under the pin head |
| `ring_gap_mm` | mm | scalar | gap round the pin and between b's face and the ring (polygon-exact) |
| `min_gap_mm` | mm | scalar | smallest gap in the joint as printed, the stop faces included |
| `stop_deg` | deg | scalar | turn to each side at which the bodies meet |
| `ring_span_mm` | mm | scalar | free span of the ring's first layers over the tongue's slot |
| `ring_r_mm` | mm | scalar | outer radius of the ring |
| `ring_h_mm` | mm | scalar | height of the ring |
| `joint` | str | map | revolute joint for asm.create: name kind parent child origin_mm axis range_deg |

## Interpretation

part = (body - cut_<p>) + add_<p>; models.out carries the intents. A scale too small for the fits is
E_PARAM_RANGE (retry: the least scale). The ring prints in the air over ring_span_mm; too far warns.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

scale 1 (neck r 2.5) with the generic printer's fits, swinging 30 deg to each side

Pass this object to the MCP tool `cad_call`. For `cadforai print.pip_swivel --json -` send just `params` on stdin.

```json
{
  "op": "print.pip_swivel",
  "params": {
    "at_mm": [
      0,
      0,
      0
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
    "joint": {
      "axis": [
        0,
        0,
        1
      ],
      "child": "b",
      "home_deg": 0,
      "kind": "revolute",
      "name": "pip_swivel1",
      "origin_mm": [
        0,
        0,
        0
      ],
      "parent": "a",
      "range_deg": [
        -30,
        30
      ]
    },
    "min_gap_mm": 0.35,
    "neck_r_mm": 2.5,
    "ring_gap_mm": 0.35,
    "ring_h_mm": 11.95,
    "ring_r_mm": 5.95,
    "ring_span_mm": 11.984,
    "stop_deg": 30
  },
  "method": "exact_mesh",
  "models": {
    "add_a": "pip_swivel1-add_a@v1",
    "add_b": "pip_swivel1-add_b@v1",
    "cut_a": "pip_swivel1-cut_a@v1",
    "cut_b": "pip_swivel1-cut_b@v1",
    "out": "pip_swivel1@v1",
    "zone": "pip_swivel1-zone@v1"
  },
  "ok": true,
  "op": "print.pip_swivel@1.0.0",
  "summary": "swivel pip_swivel1: neck r 2.50 mm, ring r 5.95 x 11.95 mm, gap 0.35 mm, stop +-30 deg, spans 12 mm over its slot"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `neck_r_mm` | 2.5 | 1e-09 |
| `ring_gap_mm` | 0.35 | 1e-09 |
| `stop_deg` | 30.0 | 1e-09 |

## Verification

- [`tests/ops/print/test_pip_swivel.py::test_radial_gap_at_aligned_turns`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_swivel.py)
- [`tests/ops/print/test_pip_swivel.py::test_bodies_meet_at_the_stop`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_swivel.py)
- [`tests/ops/print/test_pip_swivel.py::test_zone_holds_pin_and_tongue`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_swivel.py)
- [`tests/ops/print/test_pip_swivel.py::test_intents_names_and_scale`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_swivel.py)
- [`tests/ops/print/test_pip_swivel.py::test_small_scale_is_refused`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_swivel.py)
- [`tests/ops/print/test_pip_swivel.py::test_bad_inputs`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_swivel.py)
- [`tests/ops/print/test_pip_gaps.py::test_the_gap_leaves_two_layers_of_the_printer_empty`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_gaps.py)
- [`tests/ops/print/test_pip_gaps.py::test_a_small_swing_reports_the_gap_of_the_bodies`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_gaps.py)
- [`tests/ops/print/test_pip_gaps.py::test_the_reply_tells_how_far_the_ring_hangs_free`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_pip_gaps.py)
- [`tests/integration/test_moving_joints.py::test_the_swivel_of_the_guide_passes_its_own_checks`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_moving_joints.py)

[Related operations](../capabilities.md#print) · [Agent guide](../agent-guide.md) · `cadforai describe print.pip_swivel --format json`
