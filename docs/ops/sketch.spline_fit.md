# sketch.spline_fit

Fit a smooth spline through measured or digitised points, within a tolerance.

**Stable** · version 0.1.0

Creates geometry from input parameters.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `points_mm` | `list[tuple[float, float]]` | required | the points in order. |
| `tol_mm` | `float mm >0` | `0.01` | largest allowed deviation of a point from the spline. |
| `closed` | `bool` | `false` | fit a closed (periodic) spline. |
| `plane` | `PlaneSpec` | `"xy"` | xy, yz, xz, plane:z=5 or <model>::plane(<face>). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `max_dev_mm` | mm | scalar | largest distance from a given point to the fitted spline |
| `control_points` | count | scalar | control points of the fitted spline |
| `length_mm` | mm | scalar | length of the fitted spline |

## Interpretation

Uses ordered chord lengths, a natural cubic for open paths and a periodic cubic for loops.
max_dev_mm checks the observations. Between them the curve may overshoot.
Collinear samples become a line. Up to 10000 samples. B-reps use exact cubic spans.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`.

## Example 1

4 collinear points: a line fits exactly; length sqrt(3^2 + 6^2) = 6.7082

Pass this object to the MCP tool `cad_call`. For `cadforai sketch.spline_fit --json -` send just `params` on stdin.

```json
{
  "op": "sketch.spline_fit",
  "params": {
    "points_mm": [
      [
        0,
        1
      ],
      [
        1,
        3
      ],
      [
        2,
        5
      ],
      [
        3,
        7
      ]
    ]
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
    "control_points": 2,
    "length_mm": 6.708,
    "max_dev_mm": 0
  },
  "method": "cubic_fit",
  "models": {
    "out": "spline_fit1@v1"
  },
  "ok": true,
  "op": "sketch.spline_fit@0.1.0",
  "summary": "max_dev_mm 0, length_mm 6.708, control_points 2"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `max_dev_mm` | 0.0 | 1e-06 |
| `length_mm` | 6.708 | 0.006708 |

## Verification

- [`tests/ops/sketch/test_spline_fit.py::test_line`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_spline_fit.py)
- [`tests/ops/sketch/test_spline_fit.py::test_closed`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_spline_fit.py)
- [`tests/ops/sketch/test_spline_fit.py::test_error_bound`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_spline_fit.py)

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.spline_fit --format json`
