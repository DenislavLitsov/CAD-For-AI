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

Use a fresh project. The second height creates a revision of the same model.

Start in a fresh temporary workspace. Run each setup call below with `cad_call` in order. Check `ok` and wait for any job to finish before continuing.

```json
{
  "op": "mesh.primitive",
  "params": {
    "save_as": "post",
    "shape": "box",
    "size_mm": [
      10,
      10,
      20
    ]
  }
}
```

```json
{
  "op": "mesh.primitive",
  "params": {
    "save_as": "post",
    "shape": "box",
    "size_mm": [
      10,
      10,
      25
    ]
  }
}
```

Pass this object to the MCP tool `cad_call`. For `cadforai model.history --json -` send just `params` on stdin.

```json
{
  "op": "model.history",
  "params": {
    "model": "post"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {},
  "ok": true,
  "op": "model.history@1.0.0",
  "summary": "post: 2 versions, latest v2 by mesh.primitive@1.0.0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `versions[0].v` | 1 | 0 |
| `versions[1].v` | 2 | 0 |
| `versions[1].kind` | mesh | 0 |

## Verification

- [`tests/ops/model/test_history.py::test_versions_in_order`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_history.py)
- [`tests/ops/model/test_history.py::test_fixtures_and_files_have_none`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_history.py)
- [`tests/ops/model/test_history.py::test_times_are_whole_seconds`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_history.py)

[Related operations](../capabilities.md#model) · [Agent guide](../agent-guide.md) · `cadforai describe model.history --format json`
