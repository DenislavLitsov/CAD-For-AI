# fit.stackup

Stack independent toleranced dimensions or measure dimension intents.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `chain` | `list[dict]` | `[]` | links with nominal_mm, plus_mm, minus_mm (magnitudes), name, dir (+1 or -1), dist (normal or uniform). |
| `model` | `ModelRef \| None` | `null` | revision to remeasure for intents. |
| `intents` | `list[str]` | `[]` | dimension ids instead of chain. |
| `method` | `worst\|rss\|mc` | `"rss"` | worst case, RSS or Monte Carlo (0.135 to 99.865 percentiles). |
| `samples` | `int` | `100000` | mc draws, 1000 to 2000000. |
| `seed` | `int` | `0` | nonnegative mc seed. |
| `sigma` | `float` | `3` | normal half-width in standard deviations and RSS multiplier. Means use tolerance midpoints. |

Choose at most one of `chain`, `intents`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `nominal_mm` | mm | scalar | signed nominal sum |
| `min_mm` | mm | scalar | lower limit for this method |
| `max_mm` | mm | scalar | upper limit for this method |
| `range_mm` | mm | scalar | upper minus lower |
| `std_mm` | mm | scalar | standard deviation, empirical for mc |
| `contributions` | table | table | link name and pct of variance or worst-case width |
| `p00135_mm` | mm | scalar | mc 0.135th percentile |
| `p99865_mm` | mm | scalar | mc 99.865th percentile |

[Diagnostics](../errors.md) include `E_PARAM_MISSING`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_REF_NOT_FOUND`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai fit.stackup --json -` send just `params` on stdin.

```json
{
  "op": "fit.stackup",
  "params": {
    "chain": [
      {
        "minus_mm": 0.1,
        "nominal_mm": 10,
        "plus_mm": 0.1
      },
      {
        "minus_mm": 0.2,
        "nominal_mm": 20,
        "plus_mm": 0.2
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
          "1",
          20
        ],
        [
          "2",
          80
        ]
      ]
    },
    "max_mm": 30.224,
    "min_mm": 29.776,
    "nominal_mm": 30,
    "range_mm": 0.4472,
    "std_mm": 0.07454
  },
  "method": "analytic",
  "ok": true,
  "op": "fit.stackup@1.0.0",
  "summary": "rss stack 30 mm, 29.77639 to 30.22361 mm"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `nominal_mm` | 30 | 0 |
| `max_mm` | 30.2236068 | 1e-06 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai fit.stackup --json -` send just `params` on stdin.

```json
{
  "op": "fit.stackup",
  "params": {
    "chain": [
      {
        "minus_mm": 0.1,
        "nominal_mm": 10,
        "plus_mm": 0.1
      }
    ],
    "method": "mc"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `std_mm` | 0.03333333333333333 | 0.001 |

## Verification

- [`tests/ops/fit/test_stackup.py::test_worst_and_rss`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_stackup.py)
- [`tests/ops/fit/test_stackup.py::test_simulation`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_stackup.py)
- [`tests/ops/fit/test_stackup.py::test_intents`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_stackup.py)

[Related operations](../capabilities.md#fit) · [Agent guide](../agent-guide.md) · `cadforai describe fit.stackup --format json`
