# ws.models

List the stored model versions, optionally of one name or model kind.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `name` | `str \| None` | `null` | only this model name. |
| `kind` | `str \| None` | `null` | only this model kind (mesh, brep, sketch, flat, asm, ...). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `rows` | table | table | name, v, kind, hash (8 hex), op, time (unix s) of each version |
| `names` | count | scalar | distinct model names listed |
| `versions` | count | scalar | versions listed |

## Interpretation

Sorted by name and version; hash is the first 8 hex digits of the content address (name@<hash8>).

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai ws.models --json -` send just `params` on stdin.

```json
{
  "op": "ws.models",
  "params": {}
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "names": 0,
    "versions": 0
  },
  "method": "workspace",
  "ok": true,
  "op": "ws.models@1.0.0",
  "summary": "0 versions of 0 models"
}
```

## Verification

- [`tests/ops/ws/test_models.py::test_models_lists_versions_in_order`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/ws/test_models.py)

[Related operations](../capabilities.md#ws) · [Agent guide](../agent-guide.md) · `cadforai describe ws.models --format json`
