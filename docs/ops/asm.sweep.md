# asm.sweep

Find the smallest gap over a joint range or a path of assembly poses.

**Beta** · version 1.0.2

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

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `poses` | count | scalar | poses evaluated |
| `min_gap_mm` | mm | scalar | smallest measured gap |
| `at_deg` | deg | scalar | revolute coordinate at minimum |
| `at_mm` | mm | scalar | prismatic coordinate at minimum |
| `at_path_ratio` | ratio | scalar | fraction of keyframe intervals at minimum |
| `at_pose` | factor | map | free joint readings in degrees or mm at the minimum |
| `pair` | ref | list | closest pair of part references |
| `first_contact_deg` | deg | scalar | first touching or overlapping angle |
| `max_overlap_mm3` | mm3 | scalar | largest sampled shared volume |
| `interference_range_deg` | deg | list | first and last angles of sampled overlap |
| `also` | table | table | pose, op, verdict and summary of each additional check |

## Interpretation

Sampled on meshes. Unresolved clearance gives incomplete. Replay at_pose with asm.interference.

[Diagnostics](../errors.md) include `E_PARAM_MISSING`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_PARAM_TYPE`, `E_UNIT_DIMENSION`, `E_TOO_LARGE`.

## Example 1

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
    "interference_range_deg": null,
    "max_overlap_mm3": 0,
    "min_gap_mm": 0,
    "pair": [
      "base/all",
      "lid/all"
    ],
    "poses": 145
  },
  "method": "sampled",
  "ok": true,
  "op": "asm.sweep@1.0.2",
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

## Example 3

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

## Verification

- [`tests/ops/asm/test_sweep.py::test_polygon_clearance`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep.py)
- [`tests/ops/asm/test_sweep.py::test_thin_wall`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep.py)
- [`tests/ops/asm/test_sweep.py::test_path`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep.py)
- [`tests/ops/asm/test_sweep.py::test_slide_fixture_has_closed_form_gap_in_either_direction`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep.py)
- [`tests/ops/asm/test_sweep.py::test_rotating_shared_edge_stays_in_contact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_sweep.py)

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.sweep --format json`
