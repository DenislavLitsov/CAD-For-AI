# ws.gc

Free disk space: evict old cache entries, then remove objects no kept version uses.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `keep_versions` | `int >=1` | `5` | newest versions kept per model name. |
| `max_cache_gb` | `float gb >=0 \| None` | `null` | cache size limit; default settings.cache_gb. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `freed_mb` | mb | scalar | disk space freed: evicted cache outputs, objects, files of checks |
| `objects_removed` | count | scalar | model objects removed (by eviction and by the object GC) |
| `versions_removed` | count | scalar | model versions whose objects were removed |
| `cache_entries_evicted` | count | scalar | result-cache entries evicted (least recently used) |

## Interpretation

Kept: the newest keep_versions of every name, parts of kept assemblies, models of results named by
baselines and indexes, and anything used or written in the last minute. Evicting an entry deletes its
produced files and unnamed models. The files that checks have exported go too; freed_mb counts all of it.
What is removed is gone for good, so the folder must be named (--ws, workspace=, cad_session, cad.session
or CADFORAI_WORKSPACE). In a folder found in another way, such as the project of the viewer, the call is
refused.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_WS_NOT_NAMED`, `E_PARAM_CONFLICT`.

## Example 1

Use a new empty workspace to verify the no-op case. This operation can delete history in a populated project.

Pass this object to the MCP tool `cad_call`. For `cadforai ws.gc --json -` send just `params` on stdin.

```json
{
  "op": "ws.gc",
  "params": {
    "keep_versions": 5
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "cache_entries_evicted": 0,
    "freed_mb": 0,
    "objects_removed": 0,
    "versions_removed": 0
  },
  "method": "workspace",
  "ok": true,
  "op": "ws.gc@1.0.0",
  "summary": "freed 0.000 MB: 0 objects, 0 versions, 0 cache entries"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `versions_removed` | 0 | 0 |
| `objects_removed` | 0 | 0 |
| `cache_entries_evicted` | 0 | 0 |

## Verification

- [`tests/ops/ws/test_gc.py::test_gc_keeps_the_newest_versions`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/ws/test_gc.py)
- [`tests/ops/ws/test_gc.py::test_gc_counts_what_eviction_frees`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/ws/test_gc.py)
- [`tests/ops/ws/test_gc.py::test_gc_rejects_keeping_nothing`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/ws/test_gc.py)
- [`tests/unit/core/test_folder_notes.py::test_the_cleanup_needs_a_named_folder`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/unit/core/test_folder_notes.py)

[Related operations](../capabilities.md#ws) · [Agent guide](../agent-guide.md) · `cadforai describe ws.gc --format json`
