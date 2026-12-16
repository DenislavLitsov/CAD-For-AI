# std.spring

Make a free or compressed spring along +Z. Use calc.spring for rate and load.

**Beta** · version 1.2.0

Creates geometry from input parameters.
Output model kind is `any`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `wire_d_mm` | `float mm >0` | required | round wire diameter. |
| `mean_d_mm` | `float mm >0` | required | coil centerline diameter. |
| `free_length_mm` | `float mm >0` | required | unloaded length above coil bind. |
| `active_coils` | `float` | required | deflecting turns. |
| `ends` | `closed_ground\|closed\|open` | `"closed_ground"` | closed ends add two inactive turns. |
| `kernel` | `mesh\|brep` | `"mesh"` | triangle mesh or swept B-rep. |
| `compression_mm` | `float mm >=0` | `0` | shortening from the free height, strictly below coil bind. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `solid_length_mm` | mm | scalar | length at coil bind |
| `pitch_mm` | mm | scalar | nominal axial rise per active turn |
| `total_coils` | factor | scalar | active and end turns |
| `free_length_mm` | mm | scalar | unloaded axial length |
| `travel_mm` | mm | scalar | free length minus solid length |
| `working_length_mm` | mm | scalar | height of the generated spring |
| `remaining_travel_mm` | mm | scalar | working length minus solid length |
| `outer_d_mm` | mm | scalar | nominal outside diameter |
| `inner_d_mm` | mm | scalar | nominal diameter inside the wire |
| `active_pitch_mm` | mm | scalar | modelled rise per active turn after end separation |

## Interpretation

Geometric envelope at fixed mean diameter. Does not solve deformation or contact.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_TOO_LARGE`, `E_DEP_MISSING`, `E_GEOM_OP_FAILED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai std.spring --json -` send just `params` on stdin.

```json
{
  "op": "std.spring",
  "params": {
    "active_coils": 10,
    "free_length_mm": 20,
    "mean_d_mm": 10,
    "wire_d_mm": 1
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.011
  },
  "data": {
    "active_pitch_mm": 1.8,
    "free_length_mm": 20,
    "inner_d_mm": 9,
    "outer_d_mm": 11,
    "pitch_mm": 1.8,
    "remaining_travel_mm": 8,
    "solid_length_mm": 12,
    "total_coils": 12,
    "travel_mm": 8,
    "working_length_mm": 20
  },
  "method": "tess",
  "models": {
    "out": "spring1@v1"
  },
  "ok": true,
  "op": "std.spring@1.2.0",
  "summary": "12 turns, 1.8 mm pitch, 20 mm free, 12 mm solid"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `solid_length_mm` | 12 | 0 |
| `pitch_mm` | 1.8 | 1e-06 |
| `total_coils` | 12 | 0 |
| `working_length_mm` | 20 | 0 |

## Example 2

Check the installed envelope with 3 mm of travel already used.

Pass this object to the MCP tool `cad_call`. For `cadforai std.spring --json -` send just `params` on stdin.

```json
{
  "op": "std.spring",
  "params": {
    "active_coils": 10,
    "compression_mm": 3,
    "free_length_mm": 20,
    "mean_d_mm": 10,
    "wire_d_mm": 1
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `working_length_mm` | 17 | 0 |
| `pitch_mm` | 1.5 | 1e-06 |
| `remaining_travel_mm` | 5 | 0 |

## Verification

- [`tests/ops/std/test_spring.py::test_geometry`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_spring.py)
- [`tests/ops/std/test_spring.py::test_small_ground_spring_has_trimmed_bounds`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_spring.py)
- [`tests/ops/calc/test_mechanical_envelopes.py::test_installed_spring_height_and_force_against_coil_count`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical_envelopes.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.spring --format json`
