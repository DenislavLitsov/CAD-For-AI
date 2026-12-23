# ws.info

Describe the workspace: root, models, versions, stored results, cache size, running jobs.

**Stable** · version 1.0.0

## Inputs

No parameters required.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `root` | path | scalar | the workspace root |
| `default` | bool | scalar | the per-user default workspace (no usable folder was named, found or shown) |
| `models` | count | scalar | model names |
| `versions` | count | scalar | stored model versions |
| `results` | count | scalar | stored results |
| `cache_mb` | mb | scalar | size of .cadforai/ |
| `jobs_running` | count | scalar | jobs queued or running |

## Interpretation

Unnamed, it is the project at or above the start folder, the start folder itself (never a home or system
folder), the viewer's project, or the per-user default.

## Example 1

In a fresh explicit project, save one block and check the workspace totals.

Start in a fresh temporary workspace. Run each setup call below with `cad_call` in order. Check `ok` and wait for any job to finish before continuing.

```json
{
  "op": "mesh.primitive",
  "params": {
    "save_as": "block",
    "shape": "box",
    "size_mm": [
      10,
      20,
      30
    ]
  }
}
```

Pass this object to the MCP tool `cad_call`. For `cadforai ws.info --json -` send just `params` on stdin.

```json
{
  "op": "ws.info",
  "params": {}
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "default": false,
    "jobs_running": 0,
    "models": 1,
    "versions": 1
  },
  "method": "workspace",
  "ok": true,
  "op": "ws.info@1.0.0",
  "summary": "workspace: 1 models, 1 versions, 0 jobs running"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `models` | 1 | 0 |
| `versions` | 1 | 0 |
| `default` | False | 0 |

## Verification

- [`tests/ops/ws/test_info.py::test_info_counts_models_and_versions`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/ws/test_info.py)

[Related operations](../capabilities.md#ws) · [Agent guide](../agent-guide.md) · `cadforai describe ws.info --format json`
