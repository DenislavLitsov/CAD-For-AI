# part.thread

Thread a hole wall or a round boss: cosmetic record, or modelled helical groove (beta).

**Beta** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `face` | `OneFace` | required | a hole wall (internal) or a round boss (external). |
| `spec` | `str` | `"M6x1"` | designation such as M6x1; d and pitch from std.thread. |
| `length_mm` | `float mm >0 \| None` | `null` | from the face's open end (default: the whole face). |
| `modelled` | `bool` | `false` | cut the helical groove (beta, slow). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `d_mm` | mm | scalar | nominal (major) diameter |
| `pitch_mm` | mm | scalar | thread pitch |
| `length_mm` | mm | scalar | threaded length along the face |

## Interpretation

Cosmetic: tag thread_<k>, a dimension intent and meta.threads; geometry unchanged. Modelled (beta): ISO
68-1 groove on the exact helix (roles thread), up to 0.2 P short of a face end; it must remove its screw
volume within 2 %, else E_GEOM_OP_FAILED, retry modelled=false.

[Diagnostics](../errors.md) include `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_GEOM_OP_FAILED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.thread --json -` send just `params` on stdin.

```json
{
  "op": "part.thread",
  "params": {
    "face": "hole.wall[0]",
    "model": "fixture:plate_holes:kernel=brep,n=1,d_mm=5",
    "spec": "M6x1"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-06
  },
  "data": {
    "d_mm": 6,
    "length_mm": 5,
    "pitch_mm": 1
  },
  "method": "exact_brep",
  "models": {
    "out": "plate_holes@v1"
  },
  "ok": true,
  "op": "part.thread@1.0.0",
  "summary": "d_mm 6, pitch_mm 1, length_mm 5"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `d_mm` | 6 | 0 |
| `pitch_mm` | 1 | 0 |

## Verification

- [`tests/ops/part/test_thread.py::test_cosmetic_thread_takes_d_and_pitch_from_std_thread`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_thread.py)
- [`tests/ops/part/test_thread.py::test_cosmetic_thread_tag_and_intent_survive_later_ops`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_thread.py)
- [`tests/ops/part/test_thread.py::test_wrong_hole_size_and_flat_face_are_rejected`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_thread.py)
- [`tests/ops/part/test_thread.py::test_modelled_internal_thread_removes_the_screw_volume`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_thread.py)
- [`tests/ops/part/test_thread.py::test_modelled_external_thread_on_a_plain_boss`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_thread.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.thread --format json`
