# sketch.path

A sketch from SVG path data in mm (M L H V C S Q T A Z, absolute and relative).

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `d` | `str` | required | path data, e.g. "M0 0 H60 V40 H0 Z"; coordinates in mm, y up. |
| `scale` | `float` | `1.0` | factor applied to every coordinate. |
| `plane` | `PlaneSpec` | `"xy"` | xy, yz, xz, plane:z=5 or <model>::plane(<face>) (origin: face centroid). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | area of the closed profiles (even-odd where they cross) |
| `perimeter_mm` | mm | scalar | length of the closed profile loops |
| `loops` | count | scalar | closed loops (outer and holes) |
| `open_ends` | count | scalar | chain ends that do not close |

## Interpretation

Circular arcs stay true arcs; Bezier curves and elliptical arcs become splines (tess_tol_mm).

[Diagnostics](../errors.md) include `E_PARAM_TYPE`, `E_PARAM_RANGE`, `SKETCH_OPEN_END`, `SKETCH_BRANCH`, `SKETCH_SELF_INTERSECTION`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai sketch.path --json -` send just `params` on stdin.

```json
{
  "op": "sketch.path",
  "params": {
    "d": "M0 0 H60 V40 H0 Z"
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
    "area_mm2": 2400,
    "loops": 1,
    "open_ends": 0,
    "perimeter_mm": 200
  },
  "method": "analytic",
  "models": {
    "out": "path1@v1"
  },
  "ok": true,
  "op": "sketch.path@1.0.0",
  "summary": "area_mm2 2400, perimeter_mm 200, loops 1"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 2400.0 | 1e-06 |
| `loops` | 1 | 0 |

## Verification

- [`tests/ops/sketch/test_path.py::test_rect_path`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_path.py)
- [`tests/ops/sketch/test_path.py::test_true_arc`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_path.py)
- [`tests/ops/sketch/test_path.py::test_syntax_error`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_path.py)

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.path --format json`
