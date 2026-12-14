# std.bearing

Build a deep-groove bearing envelope and look up its catalogue mass and load ratings.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `any`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `designation` | `str` | `"608"` | code such as 608 or 6202, see std.lookup table=bearings_ball. |
| `kernel` | `brep\|mesh` | `"brep"` | B-rep or triangle mesh. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `d_mm` | mm | scalar | bore diameter |
| `outer_d_mm` | mm | scalar | outer diameter |
| `width_mm` | mm | scalar | axial width |
| `cr_n` | n | scalar | dynamic radial rating |
| `c0r_n` | n | scalar | static radial rating |
| `mass_g` | g | scalar | catalogue mass |

## Interpretation

The envelope is an annulus on +Z from z=0. Ratings depend on the supplier.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_SCHEMA_INVALID`, `E_DEP_MISSING`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai std.bearing --json -` send just `params` on stdin.

```json
{
  "op": "std.bearing",
  "params": {
    "kernel": "mesh"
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
    "c0r_n": 1380,
    "cr_n": 3320,
    "d_mm": 8,
    "mass_g": 11,
    "outer_d_mm": 22,
    "width_mm": 7
  },
  "method": "tess",
  "models": {
    "out": "bearing1@v1"
  },
  "ok": true,
  "op": "std.bearing@1.0.0",
  "summary": "608 envelope 8 x 22 x 7 mm, catalogue 11 g"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `d_mm` | 8 | 0 |
| `outer_d_mm` | 22 | 0 |
| `width_mm` | 7 | 0 |

## Verification

- [`tests/ops/std/test_bearing.py::test_608`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_bearing.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.bearing --format json`
