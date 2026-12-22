# meta.validation

Show how an op is validated: stability, tests, examples re-run against expectations.

**Stable** · version 1.1.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `op` | `str` | required | the op name, e.g. measure.mass. |
| `live_tools` | `bool` | `false` | allow the slicer discovery and live slice examples to launch installed slicers. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `stability` | str | scalar | planned, experimental, beta, stable or deprecated |
| `validated_by` | str | list | the acceptance tests (pytest node ids) |
| `rows` | table | table | test, expected, actual, tol (absolute), status of each expectation |
| `failed` | count | scalar | rows whose actual value misses the expectation or errors |
| `evaluated` | count | scalar | expectations run, including failed attempts |
| `skipped` | count | scalar | expectations skipped for missing dependencies or disabled live probes |

## Interpretation

Each example runs in a fresh temporary project. Missing tools are skipped.
An external program failure counts as an error. No evaluated rows means no verdict.
Planned interfaces list their cases without running them.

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
    "evaluated": 3,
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
        ],
        [
          "example[1] canonical_unit",
          "nmm",
          "nmm",
          0,
          "pass"
        ],
        [
          "example[1] dimension",
          "torque",
          "torque",
          0,
          "pass"
        ]
      ]
    },
    "skipped": 0,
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
  "op": "meta.validation@1.1.0",
  "summary": "meta.units stable: 5 tests; examples 3/3 pass",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `failed` | 0 | 0 |
| `evaluated` | 3 | 0 |
| `skipped` | 0 | 0 |

## Verification

- [`tests/ops/meta/test_validation.py::test_examples_rerun_against_expectations`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/meta/test_validation.py)
- [`tests/ops/meta/test_validation.py::test_wrong_expectation_fails_and_repaired_passes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/meta/test_validation.py)
- [`tests/ops/meta/test_validation.py::test_planned_case_with_text_and_zero`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/meta/test_validation.py)

[Related operations](../capabilities.md#meta) · [Agent guide](../agent-guide.md) · `cadforai describe meta.validation --format json`
