# viewer.focus

Show a pinned model, face, finding or measured distance in the local viewer.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `target` | `str` | `""` | saved model or entity such as bracket@v1::hole.wall[0]. |
| `result` | `ResultRef \| None` | `null` | saved check or measure.distance r:ID. Uses the measured revision and pose. |
| `finding` | `str \| None` | `null` | report letter, starting at A. |
| `text` | `str` | `""` | optional plain text, up to 2000 characters. |
| `pose` | `dict[str, float \| str] \| None` | `null` | free joint positions for an assembly target without a report. |
| `view_id` | `str \| None` | `null` | a saved view from viewer.views, instead of a target, report or pose. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `shown` | bool | scalar | posted to an open viewer, without confirming a human saw it |
| `viewer` | enum | scalar | open, closed or elsewhere |
| `model` | ref | scalar | pinned model, null for a status check |
| `queued` | bool | scalar | signed callout saved in this workspace |
| `ttl_s` | s | scalar | lifetime of a callout |

## Interpretation

No arguments checks status. Each request replaces the last and expires after five minutes.
For a dimension, pass only the distance result and optional text. Both endpoints must
share one saved model revision. Search bounds cannot be displayed as measurements.
The user can choose Show or Dismiss. Camera following is opt-in and excludes reports.
A request never replaces the human selection or confirms that the person saw it.

[Diagnostics](../errors.md) include `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`, `E_REF_STALE`, `E_REF_SYNTAX`, `E_PARAM_TYPE`, `E_PARAM_MISSING`, `E_PARAM_CONFLICT`, `E_PARAM_UNKNOWN`, `E_PARAM_RANGE`, `E_KERNEL_MISMATCH`, `E_SCHEMA_INVALID`, `E_TOO_LARGE`, `E_PATH_OUTSIDE`, `W_VIEWER_ELSEWHERE`.

## Example 1

Check the viewer and callout lifetime without publishing a request.

Pass this object to the MCP tool `cad_call`. For `cadforai viewer.focus --json -` send just `params` on stdin.

```json
{
  "op": "viewer.focus",
  "params": {}
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "model": null,
    "queued": false,
    "ttl_s": 300
  },
  "ok": true,
  "op": "viewer.focus@1.0.0",
  "summary": "Viewer callouts expire after 5 minutes"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `ttl_s` | 300 | 0 |

## Verification

- [`tests/ops/viewer/test_focus.py::test_face_and_dismiss`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/viewer/test_focus.py)
- [`tests/ops/viewer/test_focus.py::test_report_finding`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/viewer/test_focus.py)
- [`tests/ops/viewer/test_focus.py::test_distance_callout_keeps_both_endpoints_on_the_measured_revision`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/viewer/test_focus.py)

[Related operations](../capabilities.md#viewer) · [Agent guide](../agent-guide.md) · `cadforai describe viewer.focus --format json`
