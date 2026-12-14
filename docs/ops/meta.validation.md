# meta.validation

Show how an op is validated: stability, tests, examples re-run against expectations.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `op` | `str` | required | the op name, e.g. measure.mass. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `stability` | str | scalar | planned, experimental, beta, stable or deprecated |
| `validated_by` | str | list | the acceptance tests (pytest node ids) |
| `rows` | table | table | test, expected, actual, tol (absolute), status of each expectation |
| `failed` | count | scalar | rows whose actual value misses the expectation or errors |

## Interpretation

Example rows re-run the op (cached runs are reused); a row whose op needs a missing tool is "skipped".
Paths index lists and tables by row (seams[0].count); expected text and lists compare equal.
The verdict judges re-run rows only: none (no expectation, all skipped) gives no verdict. Planned ops
list their acceptance cases with status "planned".

[Diagnostics](../errors.md) include `E_OP_UNKNOWN`.

## Example 1

meta.units: 0.25 in = 6.35 mm, re-run within tolerance

Pass this object to the MCP tool `cad_call`. For `cadforai meta.validation --json -` send just `params` on stdin.

```json
{
  "op": "meta.validation",
  "params": {
    "op": "meta.units"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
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
        "validation.failed",
        "pass",
        0,
        0,
        0
      ]
    ]
  },
  "data": {
    "failed": 0,
    "rows": {
      "cols": [
        "test",
        "expected",
        "actual",
        "tol",
        "status"
      ],
      "rows": [
        [
          "example[0] canonical_value",
          6.35,
          6.35,
          1e-09,
          "pass"
        ]
      ]
    },
    "stability": "stable",
    "validated_by": [
      "tests/ops/meta/test_units.py::test_inch_to_mm",
      "tests/ops/meta/test_units.py::test_named_target_units",
      "tests/ops/meta/test_units.py::test_temperature_offsets",
      "tests/ops/meta/test_units.py::test_spelling_of_two_dimensions",
      "tests/ops/meta/test_units.py::test_listing"
    ]
  },
  "method": "examples",
  "ok": true,
  "op": "meta.validation@1.0.0",
  "summary": "meta.units stable: 5 tests; examples 1/1 pass",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `failed` | 0.0 | 0.0 |

## Verification

- [`tests/ops/meta/test_validation.py::test_examples_rerun_against_expectations`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/meta/test_validation.py)
- [`tests/ops/meta/test_validation.py::test_wrong_expectation_fails_and_repaired_passes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/meta/test_validation.py)
- [`tests/ops/meta/test_validation.py::test_planned_op_lists_its_cases`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/meta/test_validation.py)

[Related operations](../capabilities.md#meta) · [Agent guide](../agent-guide.md) · `cadforai describe meta.validation --format json`
