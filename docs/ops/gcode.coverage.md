# gcode.coverage

Per-zone fill, line direction along the load and bare spots of the printed beads.

**Stable** · version 1.0.0

Accepted model kinds include toolpath, mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `toolpath` | `ToolpathIn` | required | the printed toolpath (or a .gcode path). |
| `model` | `MeshIn` | required | the model sliced (solid_zone intents name zones). |
| `zones` | `intents \| list[str]` | `"intents"` | intents, or zone models or selectors (bodies, faces + 4 mm). |
| `load_dir` | `Dir3 \| None` | `null` | load direction for every zone (default: the intent's). |
| `along_deg` | `float deg >0 <=90` | `30` | a bead within this angle of the projected load runs along it. |
| `reach_mm` | `float mm >0 \| None` | `null` | distance from selected faces, default from the intent or 4 mm. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `fill_min_ratio` | ratio | scalar | least bead-covered share of a zone section (zone nearest its limit) |
| `along_min_ratio` | ratio | scalar | least share of bead length within along_deg of the load |
| `zones` | table | table | per zone: zone fill_min_ratio along_min_ratio bare_spot_max_mm layers |

## Interpretation

Limits from the intents (fill 0.9, along 0.7); unprinted layers fill 0.

[Diagnostics](../errors.md) include `E_TWIN_REGISTRATION`, `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_REF_NOT_FOUND`, `E_KERNEL_MISMATCH`, `GCODE_ZONE_FILL`, `GCODE_ZONE_ACROSS`, `GCODE_BARE_SPOT`.

## Example 1

the two-wall hollow neck: 1 - ((a - w - s) / a)^2 = 0.519 of the 64-gon section is plastic

Pass this object to the MCP tool `cad_call`. For `cadforai gcode.coverage --json -` send just `params` on stdin.

```json
{
  "op": "gcode.coverage",
  "params": {
    "model": "fixture:cylinder:r_mm=2.8,h_mm=10,segments=64",
    "toolpath": "fixture:gcode_neck",
    "zones": [
      "bodies()"
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.04,
    "abs_ratio": 0.014302942806719907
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
        "gcode.fill_min_ratio",
        "fail",
        0.519,
        0.9,
        -0.381
      ]
    ]
  },
  "data": {
    "along_min_ratio": null,
    "fill_min_ratio": 0.519,
    "zones": {
      "cols": [
        "zone",
        "fill_min_ratio",
        "along_min_ratio",
        "bare_spot_max_mm",
        "layers"
      ],
      "rows": [
        [
          "bodies()",
          0.519,
          null,
          3.857,
          50
        ]
      ]
    }
  },
  "findings": {
    "n": 2,
    "top": [
      {
        "at": [
          0,
          0,
          0.1
        ],
        "code": "GCODE_ZONE_FILL",
        "hint": "zone bodies() prints 52% solid: give it solid infill (print.zones)",
        "limit": 0.9,
        "ref": "bodies()",
        "sev": "fail",
        "size": 0.3812,
        "unit": "ratio",
        "value": 0.5188
      },
      {
        "at": [
          0,
          0,
          0.1
        ],
        "code": "GCODE_BARE_SPOT",
        "hint": "zone bodies() is hollow or sparse: the spot is its unfilled core, not a lost line",
        "limit": 0.45,
        "ref": "bodies()",
        "sev": "warn",
        "size": 3.857,
        "unit": "mm",
        "value": 3.857
      }
    ]
  },
  "method": "toolpath",
  "ok": true,
  "op": "gcode.coverage@1.0.0",
  "summary": "fill 0.519, along n/a, bare 3.86 mm",
  "verdict": "fail"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `fill_min_ratio` | 0.519 | 0.01 |

## Verification

- [`tests/ops/gcode/test_coverage.py::test_two_wall_hollow_neck_matches_filled_area`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_coverage.py)
- [`tests/ops/gcode/test_coverage.py::test_solid_zone_reach_is_preserved_in_intent_checks`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_coverage.py)
- [`tests/ops/gcode/test_coverage.py::test_solid_neck_fills_and_passes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_coverage.py)
- [`tests/ops/gcode/test_coverage.py::test_lines_across_the_load_fail_along`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_coverage.py)
- [`tests/ops/gcode/test_coverage.py::test_intents_and_face_zones`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_coverage.py)
- [`tests/ops/gcode/test_coverage.py::test_missing_line_leaves_a_bare_spot`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_coverage.py)
- [`tests/ops/gcode/test_coverage.py::test_truncated_print_fills_zero`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_coverage.py)
- [`tests/ops/gcode/test_coverage.py::test_near_result_warns`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_coverage.py)

[Related operations](../capabilities.md#gcode) · [Agent guide](../agent-guide.md) · `cadforai describe gcode.coverage --format json`
