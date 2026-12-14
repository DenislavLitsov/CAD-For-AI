# sketch.circle

A circle; edge key c.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `r_mm` | `float mm >0` | required | radius. |
| `center_mm` | `tuple[float, float] mm` | `[0, 0]` | centre. |
| `plane` | `PlaneSpec` | `"xy"` | xy, yz, xz, plane:z=5 or <model>::plane(<face>) (origin: face centroid). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | enclosed area, exact for lines and arcs |
| `perimeter_mm` | mm | scalar | outline length |

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai sketch.circle --json -` send just `params` on stdin.

```json
{
  "op": "sketch.circle",
  "params": {
    "r_mm": 5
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
    "area_mm2": 78.54,
    "perimeter_mm": 31.416
  },
  "method": "analytic",
  "models": {
    "out": "circle1@v1"
  },
  "ok": true,
  "op": "sketch.circle@1.0.0",
  "summary": "area_mm2 78.54, perimeter_mm 31.416"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 78.5398 | 0.0001 |
| `perimeter_mm` | 31.4159 | 0.0001 |

## Verification

- [`tests/ops/sketch/test_circle.py::test_circle_area`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_circle.py)

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.circle --format json`
