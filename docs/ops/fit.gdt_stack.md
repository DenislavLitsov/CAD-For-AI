# fit.gdt_stack

Combine dimensional and geometric tolerances in a linear stack.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `chain` | `list[dict]` | required | dimension links as in fit.stackup or position links with position_d_mm, the diameter of the tolerance zone. A position link contributes its radius along the stack. |
| `method` | `worst\|rss` | `"worst"` | worst case or root sum of squares. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `nominal_mm` | mm | scalar | nominal stack |
| `std_mm` | mm | scalar | standard deviation of the stack |
| `contributions` | table | table | link and share of worst-case width or variance |
| `zones` | table | table | position zone and projected allowance |
| `min_mm` | mm | scalar | lower limit of the stack |
| `max_mm` | mm | scalar | upper limit of the stack |
| `range_mm` | mm | scalar | upper limit minus lower limit |

## Interpretation

Each position diameter is projected onto the stack as a symmetric radial allowance.
RSS uses the fit.stackup distribution assumptions. Datum shifts and material modifiers are excluded.

[Diagnostics](../errors.md) include `E_PARAM_MISSING`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PARAM_RANGE`, `E_TOO_LARGE`.

## Example 1

worst case at nominal 20 mm, each side adds 0.1 + 0.1 + 0.2 / 2 = 0.3 mm

Pass this object to the MCP tool `cad_call`. For `cadforai fit.gdt_stack --json -` send just `params` on stdin.

```json
{
  "op": "fit.gdt_stack",
  "params": {
    "chain": [
      {
        "minus_mm": 0.1,
        "name": "a",
        "nominal_mm": 10,
        "plus_mm": 0.1
      },
      {
        "minus_mm": 0.1,
        "name": "b",
        "nominal_mm": 10,
        "plus_mm": 0.1
      },
      {
        "name": "position",
        "position_d_mm": 0.2
      }
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "contributions": {
      "cols": [
        "name",
        "pct"
      ],
      "rows": [
        [
          "a",
          33.33
        ],
        [
          "b",
          33.33
        ],
        [
          "position",
          33.33
        ]
      ]
    },
    "max_mm": 20.3,
    "min_mm": 19.7,
    "nominal_mm": 20,
    "range_mm": 0.6,
    "std_mm": 0.05774,
    "zones": {
      "cols": [
        "name",
        "position_d_mm",
        "radius_mm"
      ],
      "rows": [
        [
          "position",
          0.2,
          0.1
        ]
      ]
    }
  },
  "method": "analytic",
  "ok": true,
  "op": "fit.gdt_stack@1.0.0",
  "summary": "worst stack 19.7 to 20.3 mm, 1 position zones"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `min_mm` | 19.7 | 1.9699999999999998e-05 |
| `max_mm` | 20.3 | 2.03e-05 |
| `range_mm` | 0.6 | 6e-07 |

## Verification

- [`tests/ops/fit/test_gdt.py::test_position_radius`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_gdt.py)
- [`tests/ops/fit/test_gdt.py::test_invalid_zone`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_gdt.py)

[Related operations](../capabilities.md#fit) · [Agent guide](../agent-guide.md) · `cadforai describe fit.gdt_stack --format json`
