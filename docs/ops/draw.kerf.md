# draw.kerf

Kerf-compensate a cut layer: outlines out, holes in by kerf_mm / 2, round corners.

**Stable** · version 1.0.0

Accepted model kinds include flat, sketch.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `target` | `FlatIn` | required | a flat (or a sketch: its profiles). |
| `kerf_mm` | `float mm >0` | required | width of material the cut removes. |
| `layer` | `str` | `"CUT"` | the layer to compensate (replaced by the tool path). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the name of target with -kerf added) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_change_mm2` | mm2 | scalar | area inside the tool paths minus the part's area |
| `contours_outer` | count | scalar | tool paths around parts (moved out by kerf/2) |
| `contours_inner` | count | scalar | tool paths inside holes (moved in by kerf/2) |
| `area_mm2` | mm2 | scalar | area inside the compensated tool paths |

## Interpretation

Each contour gets its own path: contours closer than the kerf overlap (SKETCH_KERF_GAP); a hole narrower
than the kerf is left out (SKETCH_KERF_HOLE_LOST).

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_REF_NOT_FOUND`, `E_PARAM_TYPE`, `W_SKETCH_POLYLINE`, `SKETCH_KERF_HOLE_LOST`, `SKETCH_KERF_GAP`.

## Example 1

a^2 + 2 a k + pi k^2 / 4 for a 50 mm square

Pass this object to the MCP tool `cad_call`. For `cadforai draw.kerf --json -` send just `params` on stdin.

```json
{
  "op": "draw.kerf",
  "params": {
    "kerf_mm": 0.2,
    "target": "fixture:flat_square"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-09
  },
  "data": {
    "area_change_mm2": 20.031,
    "area_mm2": 2520.031,
    "contours_inner": 0,
    "contours_outer": 1
  },
  "method": "analytic",
  "models": {
    "out": "flat_square-kerf@v1"
  },
  "ok": true,
  "op": "draw.kerf@1.0.0",
  "summary": "kerf 0.2 mm: 1 outer, 0 inner contour(s); area 2520.03 mm2 (+20.0314)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 2520.031 | 0.001 |
| `area_change_mm2` | 20.031 | 0.001 |

## Verification

- [`tests/ops/draw/test_kerf.py::test_square`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_kerf.py)
- [`tests/ops/draw/test_kerf.py::test_hole_shrinks`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_kerf.py)
- [`tests/ops/draw/test_kerf.py::test_open_contour`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_kerf.py)
- [`tests/ops/draw/test_kerf.py::test_close_contours_keep_their_paths`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_kerf.py)

[Related operations](../capabilities.md#draw) · [Agent guide](../agent-guide.md) · `cadforai describe draw.kerf --format json`
