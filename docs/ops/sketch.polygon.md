# sketch.polygon

A polygon (or an open polyline) through points; sides e0 .. e(n-1); either orientation.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `points_mm` | `list[tuple[float, float]]` | required | corner points in order (clockwise or counter-clockwise). |
| `closed` | `bool` | `true` | join the last point to the first. |
| `plane` | `PlaneSpec` | `"xy"` | xy, yz, xz, plane:z=5 or <model>::plane(<face>) (origin: face centroid). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | enclosed area, exact for lines and arcs |
| `perimeter_mm` | mm | scalar | outline length |
| `self_intersections` | count | scalar | points where sides cross or touch (0 for a simple outline) |

## Interpretation

Distinct crossings use the even-odd fill of mesh.extrude, even closer than the 1e-6 mm endpoint tolerance.
Retraced edges count once and can make the fill ambiguous. Check SKETCH_SELF_INTERSECTION and split
crossing outlines into simple loops before part.extrude.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `SKETCH_SELF_INTERSECTION`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai sketch.polygon --json -` send just `params` on stdin.

```json
{
  "op": "sketch.polygon",
  "params": {
    "points_mm": [
      [
        0,
        0
      ],
      [
        60,
        0
      ],
      [
        60,
        40
      ],
      [
        0,
        40
      ]
    ]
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
    "area_mm2": 2400,
    "perimeter_mm": 200,
    "self_intersections": 0
  },
  "method": "analytic",
  "models": {
    "out": "polygon1@v1"
  },
  "ok": true,
  "op": "sketch.polygon@1.0.0",
  "summary": "area_mm2 2400, perimeter_mm 200, self_intersections 0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 2400.0 | 1e-06 |

## Verification

- [`tests/ops/sketch/test_polygon.py::test_cw_and_ccw`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_polygon.py)
- [`tests/ops/sketch/test_polygon.py::test_bowtie`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_polygon.py)
- [`tests/ops/sketch/test_polygon.py::test_open_polyline`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_polygon.py)

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.polygon --format json`
