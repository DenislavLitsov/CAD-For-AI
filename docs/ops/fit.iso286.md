# fit.iso286

Compute ISO 286 size limits and clearance. Negative clearance means interference.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `nominal_mm` | `float mm >0` | required | basic size up to 500 mm. |
| `hole` | `str` | `"H7"` | uppercase zone and grade, e.g. H7. |
| `shaft` | `str` | `"g6"` | lowercase zone and grade, e.g. g6. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `hole_min_mm` | mm | scalar | smallest permitted hole |
| `hole_max_mm` | mm | scalar | largest permitted hole |
| `shaft_min_mm` | mm | scalar | smallest permitted shaft |
| `shaft_max_mm` | mm | scalar | largest permitted shaft |
| `clearance_min_mm` | mm | scalar | smallest hole minus largest shaft |
| `clearance_max_mm` | mm | scalar | largest hole minus smallest shaft |
| `kind` | enum | scalar | clearance, transition or interference |
| `hole_dev_um` | um | vec2 | hole deviations [lower, upper] |
| `shaft_dev_um` | um | vec2 | shaft deviations [lower, upper] |

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_SCHEMA_INVALID`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai fit.iso286 --json -` send just `params` on stdin.

```json
{
  "op": "fit.iso286",
  "params": {
    "nominal_mm": 25
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 0
  },
  "data": {
    "clearance_max_mm": 0.041,
    "clearance_min_mm": 0.007,
    "hole_dev_um": [
      0,
      21
    ],
    "hole_max_mm": 25.021,
    "hole_min_mm": 25,
    "kind": "clearance",
    "shaft_dev_um": [
      -20,
      -7
    ],
    "shaft_max_mm": 24.993,
    "shaft_min_mm": 24.98
  },
  "method": "analytic",
  "ok": true,
  "op": "fit.iso286@1.0.0",
  "summary": "25 H7/g6 clearance, gap 0.007 to 0.041 mm"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `clearance_min_mm` | 0.007 | 1e-12 |
| `clearance_max_mm` | 0.041 | 1e-12 |

## Verification

- [`tests/ops/fit/test_iso286.py::test_limits`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_iso286.py)
- [`tests/ops/fit/test_iso286.py::test_delta`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_iso286.py)

[Related operations](../capabilities.md#fit) · [Agent guide](../agent-guide.md) · `cadforai describe fit.iso286 --format json`
