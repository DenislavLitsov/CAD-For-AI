# report.regress

Turn a stored result and assertions into a regression case in a checks file.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `from_result` | `ResultRef` | required | the result to re-run (r:<id>). |
| `asserts` | `list[str]` | required | e.g. "min_gap_mm >= 0.35mm". |
| `title` | `str` | required | what the case guards. |
| `file` | `FileOut` | `"checks.cadforai.json"` | the regression file (created when missing). |
| `source` | `str` | `""` | where the case comes from. |
| `near_policy` | `warn\|fail` | `"fail"` | inside the accuracy band: fail or warn. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `id` | str | scalar | the new case id |
| `file` | path | scalar | the regression file |
| `cases` | count | scalar | cases in the file now |
| `holds` | bool | scalar | the assertions hold on the source result now |

## Interpretation

check.regress (cadforai verify) re-runs the file; holds: the assertions hold on the source result.

[Diagnostics](../errors.md) include `E_REF_NOT_FOUND`, `E_EXPR_INVALID`, `E_SCHEMA_INVALID`, `E_PARAM_RANGE`.

## Example 1

Use a fresh project. The closed lid touches the base, so the recorded clearance assertion fails.

Start in a fresh temporary workspace. Run each setup call below with `cad_call` in order. Check `ok` and wait for any job to finish before continuing.

```json
{
  "op": "asm.interference",
  "params": {
    "asm": "fixture:asm_hinge",
    "pose": {
      "hinge": 0
    }
  }
}
```

Replace the example value for `from_result` with the `id` returned by setup call 1.

Pass this object to the MCP tool `cad_call`. For `cadforai report.regress --json -` send just `params` on stdin.

```json
{
  "op": "report.regress",
  "params": {
    "asserts": [
      "min_gap_mm >= 0.35mm"
    ],
    "from_result": "r:1a2b3c4d",
    "title": "lid clearance"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "cases": 1,
    "file": "checks.cadforai.json",
    "holds": false,
    "id": "R-0001"
  },
  "files": {
    "checks": "checks.cadforai.json"
  },
  "method": "analytic",
  "ok": true,
  "op": "report.regress@1.0.0",
  "summary": "case R-0001 (asm.interference) added to checks.cadforai.json; does not hold on the source result yet"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `cases` | 1 | 0 |
| `holds` | False | 0 |

## Verification

- [`tests/ops/report/test_regress.py::test_writes_a_case_that_check_regress_reruns`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/report/test_regress.py)
- [`tests/ops/report/test_regress.py::test_ids_append_and_near_policy_default`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/report/test_regress.py)
- [`tests/ops/report/test_regress.py::test_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/report/test_regress.py)

[Related operations](../capabilities.md#report) · [Agent guide](../agent-guide.md) · `cadforai describe report.regress --format json`
