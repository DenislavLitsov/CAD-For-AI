# std.thread

Make a right-hand metric thread or bore cutter along +Z and return its basic diameters.

**Beta** · version 1.1.0

Creates geometry from input parameters.
Output model kind is `any`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `spec` | `str` | `"M6x1"` | size and pitch in mm, e.g. M6x1. Omit pitch for coarse. |
| `length_mm` | `float mm >0` | `10` | height from z=0. |
| `internal` | `bool` | `false` | return the solid to subtract for a threaded bore. |
| `allowance_mm` | `float mm >=0` | `0` | radial offset, shrinking a rod or enlarging a bore. Basic dimensions stay nominal. |
| `kernel` | `mesh\|brep` | `"mesh"` | tessellated mesh or swept B-rep. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `d_mm` | mm | scalar | major diameter |
| `pitch_mm` | mm | scalar | axial pitch |
| `d2_mm` | mm | scalar | pitch diameter |
| `d1_mm` | mm | scalar | internal minor diameter |
| `d3_mm` | mm | scalar | external minor diameter |
| `surface_major_mm` | mm | scalar | modelled major diameter after radial allowance |
| `surface_minor_mm` | mm | scalar | modelled minor diameter after radial allowance |
| `surface_pitch_d_mm` | mm | scalar | modelled pitch diameter after radial allowance |
| `turns` | factor | scalar | number of pitches along the model |
| `internal` | bool | scalar | true for a bore cutter, false for a rod |

## Interpretation

The ISO 68-1 profile has a rounded external root and a flat internal crest. No end chamfer or runout.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_SCHEMA_INVALID`, `E_DEP_MISSING`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai std.thread --json -` send just `params` on stdin.

```json
{
  "op": "std.thread",
  "params": {
    "length_mm": 2,
    "spec": "M6x1"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.028669674792920177
  },
  "data": {
    "d1_mm": 4.917,
    "d2_mm": 5.35,
    "d3_mm": 4.773,
    "d_mm": 6,
    "internal": false,
    "pitch_mm": 1,
    "surface_major_mm": 6,
    "surface_minor_mm": 4.773,
    "surface_pitch_d_mm": 5.35,
    "turns": 2
  },
  "method": "tess",
  "models": {
    "out": "thread1@v1"
  },
  "ok": true,
  "op": "std.thread@1.1.0",
  "summary": "M6x1 thread, 2 mm long, radial offset 0 mm"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `d_mm` | 6 | 0 |
| `pitch_mm` | 1 | 0 |
| `d2_mm` | 5.35 | 0.0005 |
| `d1_mm` | 4.917 | 0.0005 |
| `d3_mm` | 4.773 | 0.0005 |

## Verification

- [`tests/ops/std/test_thread.py::test_m6_basic_dimensions`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_thread.py)
- [`tests/ops/std/test_thread.py::test_thread_volume`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_thread.py)
- [`tests/ops/std/test_thread.py::test_brep_thread`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_thread.py)
- [`tests/ops/std/test_thread.py::test_thread_pair_follows_screw_motion`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_thread.py)
- [`tests/integration/test_imported_mesh_limits.py::test_reopened_screw_and_thread_follow_a_pitch_per_turn`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_imported_mesh_limits.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.thread --format json`
