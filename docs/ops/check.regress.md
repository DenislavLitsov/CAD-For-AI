# check.regress

Re-run the regression cases of checks.cadforai.json; near the limit fails by default.

**Stable** · version 1.1.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `file` | `FileIn` | `"checks.cadforai.json"` | the regression file of the workspace ({"cadforai": 1, "cases": [...]}, JSON or YAML). |
| `ids` | `list[str] \| None` | `null` | only these case ids. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `cases` | table | table | per case, worst first: id status value limit (its worst assertion); why, if the values do not tell |
| `failed` | count | scalar | cases that fail or could not be judged (error) |

## Interpretation

A case is {id, title, op, with, assert: [expr], near_policy, source, pinned}; assertions read its envelope
(data, checks, verdict, ok, error, warn; bare names: data). near_policy defaults to fail: a value inside the
accuracy band on the failing side fails. Status error: not judged, see why. Models and files stay.

[Diagnostics](../errors.md) include `E_REF_NOT_FOUND`, `E_SCHEMA_INVALID`, `E_PARAM_RANGE`, `W_CASE_PINNED`.

## Example 1

In a new temporary project, record a volume threshold and verify it against the same cube.

Start in a fresh temporary workspace. Run each setup call below with `cad_call` in order. Check `ok` and wait for any job to finish before continuing.

```json
{
  "op": "design.run",
  "params": {
    "pipeline": {
      "cadforai": 1,
      "name": "volume_check",
      "steps": {
        "partsize": {
          "op": "measure.summary",
          "with": {
            "model": "fixture:cube"
          }
        },
        "recordcheck": {
          "op": "report.regress",
          "with": {
            "asserts": [
              "volume_mm3 >= 900"
            ],
            "from_result": "$partsize.id",
            "title": "volume lower bound"
          }
        }
      }
    },
    "workers": 1
  }
}
```

Pass this object to the MCP tool `cad_call`. For `cadforai check.regress --json -` send just `params` on stdin.

```json
{
  "op": "check.regress",
  "params": {}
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
        "regress.R-0001",
        "pass",
        1000,
        900,
        100
      ]
    ]
  },
  "data": {
    "cases": {
      "cols": [
        "id",
        "status",
        "value",
        "limit"
      ],
      "rows": [
        [
          "R-0001",
          "pass",
          1000,
          900
        ]
      ]
    },
    "failed": 0
  },
  "method": "analytic",
  "ok": true,
  "op": "check.regress@1.1.0",
  "summary": "1 cases: 1 pass",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `cases[0].value` | 1000 | 1e-06 |
| `cases[0].limit` | 900 | 0 |
| `cases[0].status` | pass | 0 |
| `failed` | 0 | 0 |

## Example 2

An empty project without a regression file reports zero failures and no cases.

Pass this object to the MCP tool `cad_call`. For `cadforai check.regress --json -` send just `params` on stdin.

```json
{
  "op": "check.regress",
  "params": {}
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `failed` | 0 | 0 |

## Verification

- [`tests/ops/check/test_regress.py::test_cases_pass_and_fail`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_regress.py)
- [`tests/ops/check/test_regress.py::test_near_policy_defaults_to_fail`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_regress.py)
- [`tests/ops/check/test_regress.py::test_error_envelope_cases_and_ids`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_regress.py)
- [`tests/ops/check/test_regress.py::test_missing_default_file_is_empty`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_regress.py)
- [`tests/ops/check/test_regress.py::test_reverify_after_the_model_changed`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_regress.py)
- [`tests/ops/check/test_regress.py::test_a_case_that_cannot_be_judged_tells_why`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_regress.py)
- [`tests/ops/check/test_regress.py::test_a_case_that_did_not_run_does_not_pass`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_regress.py)
- [`tests/ops/check/test_checks_change_nothing.py::test_a_checked_requirement_leaves_the_names_alone`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_checks_change_nothing.py)
- [`tests/ops/check/test_checks_change_nothing.py::test_a_case_leaves_the_file_that_it_writes_alone`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_checks_change_nothing.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.regress --format json`
