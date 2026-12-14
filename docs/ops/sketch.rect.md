# sketch.rect

A rectangle (optionally with rounded corners); edge keys n e s w, corner arcs ne nw se sw.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `w_mm` | `float mm >0` | required | width along x. |
| `h_mm` | `float mm >0` | required | height along y. |
| `center_mm` | `tuple[float, float] mm` | `[0, 0]` | centre. |
| `corner_r_mm` | `float mm >=0` | `0` | corner radius, at most min(w, h) / 2 (up to 1e-6, the join tolerance: sharp corners). |
| `plane` | `PlaneSpec` | `"xy"` | xy, yz, xz, plane:z=5 or <model>::plane(<face>) (origin: face centroid). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | enclosed area, exact for lines and arcs |
| `perimeter_mm` | mm | scalar | outline length |

## Interpretation

Edge keys n e s w (lines) and ne nw se sw (corner arcs) name extruded sides: side[n], side[ne] ...

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai sketch.rect --json -` send just `params` on stdin.

```json
{
  "op": "sketch.rect",
  "params": {
    "h_mm": 20,
    "w_mm": 40
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-12
  },
  "data": {
    "area_mm2": 800,
    "perimeter_mm": 120
  },
  "method": "analytic",
  "models": {
    "out": "rect1@v1"
  },
  "ok": true,
  "op": "sketch.rect@1.0.0",
  "summary": "area_mm2 800, perimeter_mm 120"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 800.0 | 1e-06 |
| `perimeter_mm` | 120.0 | 1e-06 |

## Verification

- [`tests/ops/sketch/test_rect.py::test_rect_area`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_rect.py)
- [`tests/ops/sketch/test_rect.py::test_rounded_rect`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_rect.py)
- [`tests/ops/sketch/test_rect.py::test_radius_too_big`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_rect.py)

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.rect --format json`
