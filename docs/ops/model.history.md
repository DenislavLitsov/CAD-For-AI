# model.history

The stored versions of a workspace model, oldest first: version, hash, kind, op, result.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | a workspace model name (any version of it: the whole history is listed); fixtures and files have no stored versions. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `versions` | table | table | v, hash (8 hex), kind, op, result, time (whole s since 1970, UTC) |

## Interpretation

Refs to a version: name@vN or name@<hash8>; result is the r:ID of the call that saved it (cadforai show).

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai model.history --json -` send just `params` on stdin.

```json
{
  "op": "model.history",
  "params": {
    "model": "fixture:cube"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {},
  "ok": true,
  "op": "model.history@1.0.0",
  "summary": "fixture:cube has no stored versions"
}
```

## Verification

- [`tests/ops/model/test_history.py::test_versions_in_order`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_history.py)
- [`tests/ops/model/test_history.py::test_fixtures_and_files_have_none`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_history.py)
- [`tests/ops/model/test_history.py::test_times_are_whole_seconds`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_history.py)

[Related operations](../capabilities.md#model) · [Agent guide](../agent-guide.md) · `cadforai describe model.history --format json`
