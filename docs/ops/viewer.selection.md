# viewer.selection

Read what the user selected in the CAD_For_AI viewer at the saved pose.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `max_items` | `int >=1 <=200` | `20` | maximum items to return. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `model` | ref | scalar | model version at pick time |
| `active` | bool | scalar | still selected |
| `age_s` | s | scalar | time since the selection changed |
| `viewer` | enum | scalar | open, closed or elsewhere |
| `latest` | bool | scalar | selection uses current model version |
| `verified` | bool | scalar | signed by this local user |
| `pose` | factor | map | free joints at pick time |
| `via` | enum | scalar | hosted for hosted selections |
| `items` | table | table | kind, pinned ref, type, radius, area, point |

## Interpretation

Confirm unverified picks with the user. Cleared picks retain the last items.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_SCHEMA_INVALID`, `E_PATH_OUTSIDE`, `W_NOTE_UNVERIFIED`, `W_REF_UNSTABLE`, `W_VIEWER_ELSEWHERE`.

## Example 1

In a fresh workspace no face is selected. Never infer a human choice from this state.

Pass this object to the MCP tool `cad_call`. For `cadforai viewer.selection --json -` send just `params` on stdin.

```json
{
  "op": "viewer.selection",
  "params": {}
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "active": false,
    "items": {
      "cols": [
        "kind",
        "ref",
        "type",
        "r_mm",
        "area_mm2",
        "at_mm"
      ],
      "rows": []
    },
    "latest": false,
    "model": null,
    "pose": {},
    "verified": false,
    "via": null
  },
  "ok": true,
  "op": "viewer.selection@1.0.0",
  "summary": "Nothing is selected in the CAD_For_AI viewer for this folder"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `active` | False | 0 |
| `verified` | False | 0 |
| `latest` | False | 0 |

## Verification

- [`tests/ops/viewer/test_selection.py::test_selection_and_clear`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/viewer/test_selection.py)
- [`tests/ops/viewer/test_selection.py::test_signed_pose`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/viewer/test_selection.py)

[Related operations](../capabilities.md#viewer) · [Agent guide](../agent-guide.md) · `cadforai describe viewer.selection --format json`
