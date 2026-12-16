# viewer.notes

Read or answer notes in the CAD_For_AI viewer for this workspace.

**Stable** · version 1.1.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `status` | `open\|answered\|done\|all` | `"open"` | list filter. |
| `ids` | `list[str] \| None` | `null` | return these pins and all verified messages in order, regardless of status. |
| `answer` | `list[str] \| None` | `null` | IDs to answer in one edit. |
| `reply` | `str \| None` | `null` | required text when answering. |
| `done` | `bool` | `true` | close answered pins, false to leave answered. |
| `base_rev` | `int \| None` | `null` | answer only if the notes revision matches the rev you read. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `open_count` | count | scalar | open notes in this folder |
| `rev` | count | scalar | notes revision to pass back as base_rev for a guarded answer |
| `notes` | table | table | id, no, reference, point, pose, text, cut, status, reply, age, by |
| `messages` | table | table | latest follow-up per pin, or ordered conversations with ids or answer |

## Interpretation

On a list, messages shows the last follow-up per pin. Read ids to get omitted or shortened messages.
Each response preserves earlier messages. On E_VIEW_STALE_REV read the pin again before answering.

[Diagnostics](../errors.md) include `E_PARAM_MISSING`, `E_PARAM_CONFLICT`, `E_PARAM_TYPE`, `E_REF_NOT_FOUND`, `E_VIEW_UNVERIFIED`, `E_VIEW_STALE_REV`, `E_TOO_LARGE`, `E_SCHEMA_INVALID`, `E_PATH_OUTSIDE`, `W_NOTE_UNVERIFIED`.

## Example 1

An empty project with no annotations has zero open notes at revision zero. Existing projects vary.

Pass this object to the MCP tool `cad_call`. For `cadforai viewer.notes --json -` send just `params` on stdin.

```json
{
  "op": "viewer.notes",
  "params": {}
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "open_count": 0,
    "rev": 0
  },
  "ok": true,
  "op": "viewer.notes@1.1.0",
  "summary": "0 open notes in the CAD_For_AI viewer"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `open_count` | 0 | 0 |
| `rev` | 0 | 0 |

## Verification

- [`tests/ops/viewer/test_notes.py::test_read_and_answer`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/viewer/test_notes.py)
- [`tests/ops/viewer/test_notes.py::test_unsigned_note`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/viewer/test_notes.py)
- [`tests/ops/viewer/test_notes.py::test_conversation_and_guarded_answer`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/viewer/test_notes.py)

[Related operations](../capabilities.md#viewer) · [Agent guide](../agent-guide.md) · `cadforai describe viewer.notes --format json`
