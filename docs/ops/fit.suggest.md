# fit.suggest

List candidate ISO fits and signed gaps. Check loads and temperature separately.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `nominal_mm` | `float mm >0` | required | basic diameter up to 500 mm. |
| `purpose` | `running\|sliding\|locational_clearance\|locational_transition\|press\|shrink` | required | intended motion or location. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `rows` | table | table | fit, clearance_min_mm and clearance_max_mm |
| `count` | count | scalar | number of candidate fits |

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_SCHEMA_INVALID`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai fit.suggest --json -` send just `params` on stdin.

```json
{
  "op": "fit.suggest",
  "params": {
    "nominal_mm": 25,
    "purpose": "sliding"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 0
  },
  "data": {
    "count": 2,
    "rows": {
      "cols": [
        "fit",
        "clearance_min_mm",
        "clearance_max_mm"
      ],
      "rows": [
        [
          "H7/g6",
          0.007,
          0.041
        ],
        [
          "G7/h6",
          0.007,
          0.041
        ]
      ]
    }
  },
  "method": "analytic",
  "ok": true,
  "op": "fit.suggest@1.0.0",
  "summary": "sliding at 25 mm: H7/g6, G7/h6"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `count` | 2 | 0 |

## Verification

- [`tests/ops/fit/test_suggest.py::test_sliding`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_suggest.py)

[Related operations](../capabilities.md#fit) · [Agent guide](../agent-guide.md) · `cadforai describe fit.suggest --format json`
