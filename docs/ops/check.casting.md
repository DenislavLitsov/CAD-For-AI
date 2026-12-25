# check.casting

Metal casting check: hot spots (last to solidify), the thinnest wall, draft, undercuts.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the cast part. |
| `pull` | `Dir3` | `"+z"` | the pattern's pull direction. |
| `min_wall_mm` | `float mm >0` | `3` | the thinnest wall that fills; hot spots are inscribed spheres over 1.5 x this. |
| `min_draft_deg` | `float deg` | `1` | least draft of a wall, whichever way it leans. A wall that leans the wrong way is an undercut. |
| `hot_spot_factor` | `float` | `1.5` | inscribed radius threshold divided by minimum wall. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `hot_spot_limit_mm` | mm | scalar | threshold for an inscribed radius |
| `peaks` | table | table | hot spot radii and centres |
| `voxel_mm` | mm | scalar | distance field resolution |
| `hot_spots` | count | scalar | local maxima of the inscribed sphere above the radius threshold |
| `wall_min_mm` | mm | scalar | thinnest wall |
| `area_below_draft_mm2` | mm2 | scalar | area drafted below the chosen threshold against the pull |
| `undercut_area_mm2` | mm2 | scalar | surface the pattern cannot release along the pull |

## Interpretation

Hot spots are connected peaks of the voxel distance to the surface. Reported radii have grid uncertainty.
Undercuts are a warning, because a core or a loose piece can form them.
This geometry screen does not simulate solidification, flow or feeding.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PROFILE_INVALID`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`, `E_TOO_LARGE`, `W_LOW_RESOLUTION`, `W_ESTIMATE`, `CASTING_HOT_SPOT`, `CASTING_WALL`, `CASTING_UNDERCUT`.

## Example 1

largest inscribed sphere: one at the 20 mm cube's centre, r 10; the plate's wall is 5

Pass this object to the MCP tool `cad_call`. For `cadforai check.casting --json -` send just `params` on stdin.

```json
{
  "op": "check.casting",
  "params": {
    "min_wall_mm": 3,
    "model": "fixture:cube_on_plate",
    "pull": "+z"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.5,
    "undercut_area_mm2": 1e-06,
    "voxel_mm": 0.5,
    "wall_min_mm": 0.001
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
        "casting.wall_min_mm",
        "pass",
        5,
        3,
        2
      ],
      [
        "casting.hot_spots",
        "warn",
        1,
        0,
        -1
      ],
      [
        "casting.area_below_draft_mm2",
        "fail",
        2800,
        0,
        -2800
      ],
      [
        "casting.undercut_area_mm2",
        "pass",
        0,
        0,
        0
      ]
    ]
  },
  "data": {
    "area_below_draft_mm2": 2800,
    "hot_spot_limit_mm": 4.5,
    "hot_spots": 1,
    "peaks": {
      "cols": [
        "radius_mm",
        "at_mm"
      ],
      "rows": [
        [
          9.75,
          [
            -0.25,
            -0.25,
            12.25
          ]
        ]
      ]
    },
    "undercut_area_mm2": 0,
    "voxel_mm": 0.5,
    "wall_min_mm": 5
  },
  "findings": {
    "n": 1,
    "top": [
      {
        "at": [
          -0.25,
          -0.25,
          12.25
        ],
        "code": "CASTING_HOT_SPOT",
        "hint": "Review this heavy section for feeding, coring and local shrinkage.",
        "limit": 4.5,
        "sev": "warn",
        "size": 9.75,
        "unit": "mm",
        "value": 9.75
      }
    ]
  },
  "method": "voxel",
  "ok": true,
  "op": "check.casting@1.0.0",
  "summary": "FAIL casting.area_below_draft_mm2 2800 mm2 > 0 mm2, casting.hot_spots 1 > 0, casting.wall_min_mm 5 mm",
  "verdict": "fail"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `hot_spots` | 1 | 0.0 |
| `wall_min_mm` | 5.0 | 0.005 |

## Verification

- [`tests/ops/check/test_processes.py::test_casting`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)
- [`tests/ops/check/test_processes.py::test_casting_reports_what_the_pattern_cannot_release`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)
- [`tests/ops/check/test_processes.py::test_draft_the_wrong_way_is_an_undercut`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)
- [`tests/ops/check/test_processes.py::test_invalid_process`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.casting --format json`
