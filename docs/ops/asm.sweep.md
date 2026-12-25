# asm.sweep

Find the smallest gap over a joint range or a path of assembly poses.

**Stable** · version 1.2.0

Accepted model kinds include asm.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `asm` | `AsmIn` | required | assembly. |
| `joint` | `str \| None` | `null` | free joint to vary, unless using path. |
| `range_deg` | `tuple[float, float] deg \| None` | `null` | start and end angle, default to the joint range. |
| `range_mm` | `tuple[float, float] mm \| None` | `null` | start and end travel, default to the joint range. |
| `path` | `list[dict[str, float \| str]]` | `[]` | two or more keyframes. Each interval has equal duration. Omitted joints start at home. |
| `step_deg` | `float deg \| auto` | `"auto"` | initial angular step, auto uses 5 degrees. |
| `pairs` | `auto\|all \| list[list[str]]` | `"auto"` | auto skips rigid pairs. Or use all or explicit part pairs. |
| `min_gap_mm` | `float mm >=0 \| None` | `null` | optional required gap. |
| `refine` | `bool` | `true` | refine local minima and first contact. |
| `also` | `list[dict]` | `[]` | extra checks per pose, e.g. [{"op":"measure.mass","with":{"material":"material:pla"}}]. |
| `step_mm` | `float mm >0` | `1.0` | maximum initial step for any linear joint, including driven axes. Defaults to 1 mm. |
| `max_relative_step_mm` | `float mm >0 \| None` | `null` | optional bound on relative point travel per interval for every selected pair. |
| `touch_mm` | `float mm >=0` | `0.0` | gaps and shared volume up to this depth count as contact, for parts from STL files. Defaults to 0. |
| `contact_step_mm` | `float mm >0 \| None` | `null` | look for overlap, not for the smallest gap: where parts keep touching, or nearly, sample once per this relative travel. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `poses` | count | scalar | poses evaluated |
| `min_gap_mm` | mm | scalar | smallest measured gap |
| `min_gap_lower_mm` | mm | scalar | lower bound on mesh separation over the entire path |
| `max_step_deg` | deg | scalar | largest sampled angular increment including driven joints |
| `max_step_mm` | mm | scalar | largest sampled linear increment including driven joints |
| `max_relative_travel_mm` | mm | scalar | largest pair travel bound between adjacent samples |
| `unresolved_intervals` | count | scalar | intervals with a possible hidden clearance violation |
| `review_interval` | factor | map | free endpoint poses, path ratios, pair and travel bound to recheck |
| `at_deg` | deg | scalar | revolute coordinate at minimum |
| `at_mm` | mm | scalar | prismatic coordinate at minimum |
| `at_path_ratio` | ratio | scalar | fraction of keyframe intervals at minimum |
| `at_pose` | factor | map | free joint readings in degrees or mm at the minimum |
| `pair` | ref | list | closest pair of part references |
| `first_contact_deg` | deg | scalar | first touching or overlapping angle |
| `first_contact_mm` | mm | scalar | first touching or overlapping linear position |
| `first_contact_path_ratio` | ratio | scalar | first detected contact along the keyframe path |
| `first_contact_pose` | factor | map | free joint readings at first detected contact |
| `first_contact_pair` | ref | list | one touching or overlapping pair at first detected contact |
| `first_overlap_deg` | deg | scalar | angle at which the parts begin to overlap |
| `first_overlap_pose` | factor | map | first sampled pose with positive shared volume |
| `first_overlap_pair` | ref | list | pair with the largest volume at first detected overlap |
| `first_overlap_path_ratio` | ratio | scalar | fraction of the full sweep at first detected overlap |
| `first_overlap_mm3` | mm3 | scalar | shared volume of the first overlap pair at its replay pose |
| `max_overlap_mm3` | mm3 | scalar | largest sampled shared volume |
| `interference_range_deg` | deg | list | first and last angles of sampled overlap |
| `interference_range_mm` | mm | list | first and last linear positions of sampled overlap |
| `also` | table | table | pose, op, verdict and summary of each additional check |

## Interpretation

Replay at_pose, first_contact_pose or first_overlap_pose with asm.interference.
Mesh contact includes tangency. Overlap requires positive volume. Both events are sampled.
A zero lower bound permits either. Unresolved gaps give incomplete unless a check fails.
Inspect unresolved_intervals and review_interval. Narrow the path or reduce step_mm or step_deg.

[Diagnostics](../errors.md) include `E_PARAM_MISSING`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_PARAM_TYPE`, `E_UNIT_DIMENSION`, `E_TOO_LARGE`.

## Example 1

the shared edge remains in contact, so zero sampled overlap still leaves clearance unresolved

Pass this object to the MCP tool `cad_call`. For `cadforai asm.sweep --json -` send just `params` on stdin.

```json
{
  "op": "asm.sweep",
  "params": {
    "asm": "fixture:asm_hinge",
    "joint": "hinge",
    "range_deg": [
      0,
      90
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_deg": 0.01,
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
        "asm.max_overlap_mm3",
        "pass",
        0,
        0,
        0
      ]
    ]
  },
  "data": {
    "at_deg": 0,
    "at_pose": {
      "hinge": 0
    },
    "first_contact_deg": 0,
    "first_contact_pair": [
      "base/all",
      "lid/all"
    ],
    "first_contact_pose": {
      "hinge": 0
    },
    "interference_range_deg": null,
    "max_overlap_mm3": 0,
    "max_relative_travel_mm": 0.5286,
    "max_step_deg": 0.625,
    "min_gap_lower_mm": 0,
    "min_gap_mm": 0,
    "pair": [
      "base/all",
      "lid/all"
    ],
    "poses": 145,
    "review_interval": {
      "from_pose": {
        "hinge": 0
      },
      "from_ratio": 0,
      "pair": [
        "base/all",
        "lid/all"
      ],
      "to_pose": {
        "hinge": 0.625
      },
      "to_ratio": 0.00694444444444,
      "travel_mm": 0.528558183207
    },
    "unresolved_intervals": 144
  },
  "method": "sampled",
  "ok": true,
  "op": "asm.sweep@1.2.0",
  "summary": "145 poses, min gap 0 mm, max overlap 0 mm3 (low resolution)",
  "verdict": "incomplete",
  "warn": [
    {
      "code": "W_LOW_RESOLUTION",
      "msg": "cannot rule out a clearance violation between samples; narrow the range"
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `min_gap_mm` | 0 | 1e-06 |
| `first_contact_deg` | 0 | 1e-06 |
| `max_step_deg` | 0.625 | 1e-08 |

## Example 2

a 4 mm linear stroke closes a 4.5 mm gap to 0.5 mm

Pass this object to the MCP tool `cad_call`. For `cadforai asm.sweep --json -` send just `params` on stdin.

```json
{
  "op": "asm.sweep",
  "params": {
    "asm": "fixture:asm_slide",
    "joint": "travel",
    "range_mm": [
      0,
      4
    ]
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `at_mm` | 4 | 1e-06 |
| `min_gap_mm` | 0.5 | 1e-06 |
| `min_gap_lower_mm` | 0.5 | 1e-06 |
| `unresolved_intervals` | 0 | 0 |

## Example 3

bound point travel even when a part is already touching a guide

Pass this object to the MCP tool `cad_call`. For `cadforai asm.sweep --json -` send just `params` on stdin.

```json
{
  "op": "asm.sweep",
  "params": {
    "asm": "fixture:asm_slide",
    "joint": "travel",
    "max_relative_step_mm": 0.125,
    "range_mm": [
      0,
      4
    ]
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `max_relative_travel_mm` | 0.125 | 1e-09 |
| `min_gap_lower_mm` | 0.5 | 1e-06 |

## Example 4

the closest pose is at the turnaround, halfway through two equal-duration intervals

Pass this object to the MCP tool `cad_call`. For `cadforai asm.sweep --json -` send just `params` on stdin.

```json
{
  "op": "asm.sweep",
  "params": {
    "also": [
      {
        "op": "measure.mass"
      }
    ],
    "asm": "fixture:asm_slide",
    "path": [
      {
        "travel": 3.9
      },
      {
        "travel": 4
      },
      {
        "travel": 3.8
      }
    ],
    "refine": false
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `at_path_ratio` | 0.5 | 1e-06 |
| `min_gap_mm` | 0.5 | 1e-06 |

## Example 5

Two 10 mm cubes touch at the start. The next sample penetrates 0.25 mm and fails.

Start in a fresh temporary workspace. Run each setup call below with `cad_call` in order. Check `ok` and wait for any job to finish before continuing.

```json
{
  "op": "asm.create",
  "params": {
    "joints": [
      {
        "axis": "+x",
        "child": "bar",
        "kind": "prismatic",
        "name": "stroke",
        "parent": "stop"
      }
    ],
    "parts": {
      "bar": "fixture:cube",
      "stop": "fixture:cube"
    },
    "save_as": "slide_stop"
  }
}
```

Pass this object to the MCP tool `cad_call`. For `cadforai asm.sweep --json -` send just `params` on stdin.

```json
{
  "op": "asm.sweep",
  "params": {
    "asm": "slide_stop@v1",
    "joint": "stroke",
    "range_mm": [
      10,
      9.5
    ],
    "refine": false
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `first_contact_mm` | 10 | 1e-08 |
| `first_overlap_mm3` | 25 | 1e-08 |
| `max_overlap_mm3` | 50 | 1e-08 |

## Verification

- [`tests/ops/asm/test_sweep.py::test_polygon_clearance`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep.py)
- [`tests/ops/asm/test_sweep.py::test_thin_wall`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep.py)
- [`tests/ops/asm/test_sweep.py::test_path`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep.py)
- [`tests/ops/asm/test_sweep.py::test_slide_fixture_has_closed_form_gap_in_either_direction`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep.py)
- [`tests/ops/asm/test_sweep.py::test_rotating_shared_edge_stays_in_contact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep.py)
- [`tests/ops/asm/test_sweep.py::test_the_angle_of_the_first_overlap_leads_back_to_the_start`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep.py)
- [`tests/ops/asm/test_sweep.py::test_overlap_up_to_a_depth_can_count_as_contact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep.py)
- [`tests/ops/asm/test_sweep_resolution.py::test_coupled_contact_order_and_replay`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep_resolution.py)
- [`tests/ops/asm/test_sweep_resolution.py::test_narrow_obstruction_on_touching_rail_requires_a_finer_linear_step`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep_resolution.py)
- [`tests/ops/asm/test_sweep_resolution.py::test_relative_step_and_first_penetration_on_guide`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep_resolution.py)
- [`tests/ops/asm/test_sweep_resolution.py::test_relative_grid_accounts_for_both_moving_parts`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep_resolution.py)
- [`tests/ops/asm/test_sweep_resolution.py::test_a_contact_step_finds_what_stands_in_the_way_of_a_long_flap`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep_resolution.py)
- [`tests/ops/asm/test_sweep_resolution.py::test_a_gap_below_the_touch_depth_is_contact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep_resolution.py)

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.sweep --format json`
