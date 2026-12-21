# std.screw

Make a metric screw with its tip at z=0 and head along +Z.

**Stable** · version 1.2.0

Creates geometry from input parameters.
Output model kind is `any`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `standard` | `str` | `"ISO4762"` | ISO4762 socket, ISO4017 hex, ISO7380 button, ISO10642 countersunk or a screw table. |
| `size` | `str` | `"M6"` | coarse size, e.g. M4. |
| `length_mm` | `float mm >0` | `20` | shank length. Includes the head for countersunk screws. |
| `thread` | `cosmetic\|modelled` | `"cosmetic"` | nominal cylinder with metadata or physical helical profile. |
| `kernel` | `brep\|mesh` | `"brep"` | B-rep or triangle mesh. |
| `hand` | `right\|left` | `"right"` | thread direction for the modelled helix or cosmetic record. |
| `grip_mm` | `float mm >=0 \| None` | `null` | axial distance from the head/shank junction to the tapped entrance, including washers. |
| `tap_depth_mm` | `float mm >0 \| None` | `null` | usable depth from that entrance to a blind stop. Omit for a through thread. |
| `min_engagement_mm` | `float mm >0 \| None` | `null` | required nominal axial overlap. Requires grip_mm. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `d_mm` | mm | scalar | nominal diameter |
| `pitch_mm` | mm | scalar | coarse pitch |
| `head_d_mm` | mm | scalar | head diameter or sharp hex across corners |
| `head_h_mm` | mm | scalar | head height |
| `thread_length_mm` | mm | scalar | length of the threaded region from the tip |
| `plain_length_mm` | mm | scalar | unthreaded length below the head |
| `overall_length_mm` | mm | scalar | end to end length including the head |
| `drive_s_mm` | mm | scalar | key or wrench across flats |
| `stress_area_mm2` | mm2 | scalar | nominal tensile stress area |
| `mass_g` | g | scalar | model volume at steel density 7.85 g/cm3 |
| `hand` | enum | scalar | right or left thread |
| `lead_mm` | mm | scalar | signed axial advance for one positive revolution around +Z |
| `reach_mm` | mm | scalar | signed projection past the grip stack |
| `engagement_mm` | mm | scalar | axial intersection of the threaded shank and tapped region |
| `engaged_turns` | factor | scalar | nominal thread engagement divided by pitch |
| `shoulder_clearance_mm` | mm | scalar | distance from the plain shank end to the tapped entrance |
| `bottom_clearance_mm` | mm | scalar | distance from tip to supplied usable depth |

## Interpretation

With grip_mm, checks positive engagement and clearance from the plain shank and any blind stop.
The countersunk reference is the narrow end of the head. Allow separately for incomplete turns,
chamfers, tolerances, material strength and the actual seating surface.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_SCHEMA_INVALID`, `E_DEP_MISSING`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`, `E_PARAM_MISSING`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai std.screw --json -` send just `params` on stdin.

```json
{
  "op": "std.screw",
  "params": {
    "kernel": "mesh",
    "size": "M4"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.01
  },
  "data": {
    "d_mm": 4,
    "drive_s_mm": 3,
    "hand": "right",
    "head_d_mm": 7,
    "head_h_mm": 4,
    "lead_mm": 0.7,
    "mass_g": 3.054,
    "overall_length_mm": 24,
    "pitch_mm": 0.7,
    "plain_length_mm": 0,
    "stress_area_mm2": 8.779,
    "thread_length_mm": 20
  },
  "method": "tess",
  "models": {
    "out": "screw1@v1"
  },
  "ok": true,
  "op": "std.screw@1.2.0",
  "summary": "ISO4762 M4 x 20 mm, cosmetic thread 20 mm, steel 3.05 g"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `head_d_mm` | 7 | 0 |
| `head_h_mm` | 4 | 0 |
| `drive_s_mm` | 3 | 0 |

## Example 2

A 20 mm stack leaves 12 nominal turns in a 14 mm usable tap depth.

Pass this object to the MCP tool `cad_call`. For `cadforai std.screw --json -` send just `params` on stdin.

```json
{
  "op": "std.screw",
  "params": {
    "grip_mm": 20,
    "hand": "left",
    "kernel": "mesh",
    "length_mm": 32,
    "min_engagement_mm": 10,
    "size": "M6",
    "tap_depth_mm": 14
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `engagement_mm` | 12 | 1e-08 |
| `bottom_clearance_mm` | 2 | 1e-08 |
| `lead_mm` | -1 | 0 |

## Verification

- [`tests/ops/std/test_screw.py::test_cap`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_screw.py)
- [`tests/ops/std/test_screw.py::test_real_helix`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_screw.py)
- [`tests/ops/std/test_screw.py::test_stack_uses_actual_thread_interval`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_screw.py)
- [`tests/integration/test_imported_mesh_limits.py::test_reopened_screw_and_thread_follow_a_pitch_per_turn`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_imported_mesh_limits.py)
- [`tests/ops/std/test_screw.py::test_custom_table`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_screw.py)
- [`tests/ops/std/test_screw.py::test_cosmetic_thread_face_ends_at_the_partial_thread_boundary`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_screw.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.screw --format json`
