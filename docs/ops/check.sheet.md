# check.sheet

Check sheet bends, straight legs, hole spacing and unrelieved fold ends.

**Stable** · version 1.3.0

Requires `brep`.

Accepted model kinds include brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | reference sheet from sheet.base, sheet.flange or sheet.from_solid. |
| `sheet` | `ProfileRef \| None` | `null` | sheet profile with shop limits. Defaults use model thickness and measured radii. |
| `shop_k_factor` | `float >=0 <=1 \| None` | `null` | optional measured neutral axis fraction. Overrides the profile value for comparison only. |
| `allowance_tolerance_mm` | `float mm >=0 \| None` | `null` | maximum absolute length change allowed per bend. Requires a shop or profile K-factor. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `thickness_mm` | mm | scalar | sheet thickness |
| `bends` | count | scalar | cylindrical bend faces |
| `min_bend_radius_mm` | mm | scalar | smallest inside radius |
| `min_flange_mm` | mm | scalar | shortest straight leg from a bend tangent |
| `min_hole_to_bend_mm` | mm | scalar | opening to bend tangent |
| `min_hole_to_edge_mm` | mm | scalar | opening to outer free edge |
| `min_hole_d_mm` | mm | scalar | smallest circular hole |
| `missing_reliefs` | count | scalar | fold ends in material without relief |
| `sheet` | ref | scalar | shop profile used, null for geometric defaults |
| `model_k_factor` | factor | scalar | neutral axis fraction used by the model |
| `profile_k_factor` | factor | scalar | selected shop neutral axis fraction, null when absent |
| `shop_k_factor` | factor | scalar | effective reference K-factor for comparing bend allowances |
| `max_allowance_change_mm` | mm | scalar | largest absolute per-bend change at the reference K-factor |
| `bend_allowances` | table | table | reference, angle, radius, model and shop lengths and signed difference |
| `tightest_rule` | str | scalar | dimensional rule with the least remaining margin, null without features |
| `tightest_margin_mm` | mm | scalar | lowest actual minus limit across the dimensional feature rows |
| `measurements` | table | table | per-feature measurements, limits, signed margins and locations |

## Interpretation

Tightest margin covers measured feature minimums. Check thickness and reliefs separately.
Compare bend_allowances at the actual model thickness. These per-bend changes do not
sum to a general blank dimension. Unfold the model for the true layout.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_PROFILE_INVALID`, `E_GEOM_OP_FAILED`, `E_PARAM_MISSING`, `E_PARAM_RANGE`, `SHEET_BEND_RADIUS`, `SHEET_SHORT_FLANGE`, `SHEET_HOLE_BEND`, `SHEET_HOLE_EDGE`, `SHEET_SMALL_HOLE`, `SHEET_RELIEF`, `SHEET_THICKNESS`, `SHEET_ALLOWANCE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai check.sheet --json -` send just `params` on stdin.

```json
{
  "op": "check.sheet",
  "params": {
    "model": "fixture:part_sheet_l"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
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
        "sheet.missing_reliefs",
        "pass",
        0,
        0,
        0
      ],
      [
        "sheet.min_bend_radius_mm",
        "pass",
        2,
        2,
        0
      ],
      [
        "sheet.min_flange_mm",
        "pass",
        16,
        8,
        8
      ]
    ]
  },
  "data": {
    "bends": 1,
    "min_bend_radius_mm": 2,
    "min_flange_mm": 16,
    "min_hole_d_mm": null,
    "min_hole_to_bend_mm": null,
    "min_hole_to_edge_mm": null,
    "missing_reliefs": 0,
    "model_k_factor": 0.5,
    "profile_k_factor": null,
    "sheet": null,
    "thickness_mm": 2,
    "tightest_margin_mm": 0,
    "tightest_rule": "min_bend_radius_mm"
  },
  "method": "exact_brep",
  "more": [
    "data.measurements"
  ],
  "ok": true,
  "op": "check.sheet@1.3.0",
  "summary": "2 mm sheet, bends 1, missing reliefs 0, failed limits 0",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `bends` | 1 | 0 |
| `min_bend_radius_mm` | 2 | 1e-06 |

## Example 2

A 90 degree bend in 2 mm material exceeds the requested allowance tolerance.

Pass this object to the MCP tool `cad_call`. For `cadforai check.sheet --json -` send just `params` on stdin.

```json
{
  "op": "check.sheet",
  "params": {
    "allowance_tolerance_mm": 0.3,
    "model": "fixture:part_sheet_l",
    "shop_k_factor": 0.325
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `max_allowance_change_mm` | 0.54977871 | 1e-06 |
| `bend_allowances[0].angle_deg` | 90 | 1e-06 |

## Verification

- [`tests/ops/check/test_sheet.py::test_bracket`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sheet.py)
- [`tests/ops/check/test_sheet.py::test_hole_to_bend`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sheet.py)
- [`tests/ops/check/test_sheet.py::test_all_violating_openings_are_located`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sheet.py)
- [`tests/ops/check/test_sheet.py::test_split_circle_and_slot_are_distinguished`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sheet.py)
- [`tests/ops/check/test_sheet.py::test_invalid_neutral_axis_is_not_accepted`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sheet.py)
- [`tests/ops/check/test_sheet.py::test_shop_allowance_matches_two_flat_patterns`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_sheet.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.sheet --format json`
