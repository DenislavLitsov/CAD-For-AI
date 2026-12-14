# check.regress

Re-run the regression cases of checks.cadforai.json; near the limit fails by default.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `file` | `FileIn` | `"checks.cadforai.json"` | the regression file of the workspace ({"cadforai": 1, "cases": [...]}, JSON or YAML). |
| `ids` | `list[str] \| None` | `null` | only these case ids. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `cases` | table | table | per case: id status value limit (its worst assertion) |
| `failed` | count | scalar | cases that fail |

## Interpretation

A case is {"id", "title", "op", "with", "assert": [expr], "near_policy", "source"}; its assertions read
its envelope (data, checks, verdict, ok, error, ...; bare names read data). near_policy defaults to fail,
so a value inside the accuracy band on the failing side fails. Without the default file: 0 cases.

[Diagnostics](../errors.md) include `E_REF_NOT_FOUND`, `E_SCHEMA_INVALID`, `E_PARAM_RANGE`.

## Example 1

the workspace's checks.cadforai.json (none in a new workspace: 0 cases)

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
  "data": {
    "cases": {
      "cols": [
        "id",
        "status",
        "value",
        "limit"
      ],
      "rows": []
    },
    "failed": 0
  },
  "method": "analytic",
  "ok": true,
  "op": "check.regress@1.0.0",
  "summary": "no checks.cadforai.json: nothing to verify (report.regress writes cases)"
}
```

## Verification

- [`tests/ops/check/test_regress.py::test_cases_pass_and_fail`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_regress.py)
- [`tests/ops/check/test_regress.py::test_near_policy_defaults_to_fail`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_regress.py)
- [`tests/ops/check/test_regress.py::test_error_envelope_cases_and_ids`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_regress.py)
- [`tests/ops/check/test_regress.py::test_missing_default_file_is_empty`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_regress.py)
- [`tests/ops/check/test_regress.py::test_reverify_after_the_model_changed`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_regress.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.regress --format json`
