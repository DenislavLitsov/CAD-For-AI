# part.thread

Thread a hole wall or a round boss with a cosmetic record or a modelled helical groove.

**Stable** · version 1.2.0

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
| `modelled` | `bool` | `false` | cut the helical groove. |
| `hand` | `right\|left` | `"right"` | right or left. The signed lead refers to the returned direction vector. |
| `min_full_turns` | `int >=1 \| None` | `null` | optionally require this many complete pitches after trimming. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `d_mm` | mm | scalar | nominal (major) diameter |
| `pitch_mm` | mm | scalar | thread pitch |
| `hand` | enum | scalar | helix direction, right or left |
| `lead_mm` | mm | scalar | signed advance per positive revolution around direction |
| `turns` | factor | scalar | resulting axial span divided by pitch |
| `full_turns` | count | scalar | whole pitches contained in the resulting span |
| `unused_wall_mm` | mm | scalar | cylindrical wall length beyond the actual end |
| `length_mm` | mm | scalar | threaded length along the face |
| `requested_length_mm` | mm | scalar | specified length or the full cylindrical wall length |
| `end_relief_mm` | mm | scalar | distance left short of the requested end |
| `start_mm` | mm | vec3 | centre of the open end |
| `end_mm` | mm | vec3 | axis point at the reported thread length |
| `direction` | factor | vec3 | unit vector from the start to the threaded end |
| `internal` | bool | scalar | true for a bore, false for a boss |
| `modelled` | bool | scalar | whether the groove was cut into the solid |
| `volume_removed_mm3` | mm3 | scalar | volume removed by the groove, zero for a cosmetic annotation |

## Interpretation

Cosmetic threads add a tag, a dimension intent and meta.threads. Modelled grooves can stop
up to 0.2 pitch short of a face end. The screw-motion volume is checked within 2 percent.
Full turns describe the axial span and exclude any prediction of manufactured thread strength.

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
    "direction": [
      0,
      0,
      -1
    ],
    "end_mm": [
      0,
      0,
      0
    ],
    "end_relief_mm": 0,
    "full_turns": 5,
    "hand": "right",
    "internal": true,
    "lead_mm": 1,
    "length_mm": 5,
    "modelled": false,
    "pitch_mm": 1,
    "requested_length_mm": 5,
    "start_mm": [
      0,
      0,
      5
    ],
    "turns": 5,
    "unused_wall_mm": 0,
    "volume_removed_mm3": 0
  },
  "method": "exact_brep",
  "models": {
    "out": "plate_holes@v1"
  },
  "ok": true,
  "op": "part.thread@1.2.0",
  "summary": "d_mm 6, pitch_mm 1, full_turns 5"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `d_mm` | 6 | 0 |
| `pitch_mm` | 1 | 0 |

## Example 2

The requested cosmetic span contains only two complete pitches. The three-turn check fails.

Pass this object to the MCP tool `cad_call`. For `cadforai part.thread --json -` send just `params` on stdin.

```json
{
  "op": "part.thread",
  "params": {
    "face": "hole.wall[0]",
    "hand": "left",
    "length_mm": 2.5,
    "min_full_turns": 3,
    "model": "fixture:plate_holes:kernel=brep,n=1,d_mm=5",
    "spec": "M6x1"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `lead_mm` | -1 | 0 |
| `full_turns` | 2 | 0 |
| `turns` | 2.5 | 1e-08 |

## Verification

- [`tests/integration/test_imported_features.py::test_rotated_imported_tap_retains_the_entry_and_thread_volume`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_imported_features.py)
- [`tests/ops/part/test_thread.py::test_cosmetic_thread_takes_d_and_pitch_from_std_thread`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_thread.py)
- [`tests/ops/part/test_thread.py::test_cosmetic_thread_tag_and_intent_survive_later_ops`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_thread.py)
- [`tests/ops/part/test_thread.py::test_wrong_hole_size_and_flat_face_are_rejected`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_thread.py)
- [`tests/ops/part/test_thread.py::test_modelled_internal_thread_removes_the_screw_volume`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_thread.py)
- [`tests/ops/part/test_thread.py::test_modelled_external_thread_on_a_plain_boss`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_thread.py)
- [`tests/ops/part/test_thread.py::test_blind_tap_starts_at_the_open_end`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_thread.py)
- [`tests/ops/part/test_thread.py::test_left_hand_length_and_engagement`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_thread.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.thread --format json`
