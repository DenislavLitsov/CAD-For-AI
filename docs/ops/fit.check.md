# fit.check

Check two cylindrical diameters against an ISO 286 fit.

**Beta** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `hole` | `OneFace` | required | inside wall selector. |
| `shaft` | `OneFace` | required | outside wall selector. |
| `fit` | `str` | `"H7/g6"` | hole/shaft tolerance classes. |
| `nominal_mm` | `float mm >0 \| None` | `null` | drawing size. Defaults to hole rounded to the nearest whole mm above 0. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `hole_d_mm` | mm | scalar | measured hole diameter |
| `shaft_d_mm` | mm | scalar | measured shaft diameter |
| `nominal_mm` | mm | scalar | basic size used for ISO limits |
| `hole_ok` | bool | scalar | hole within its limits |
| `shaft_ok` | bool | scalar | shaft within its limits |
| `clearance_mm` | mm | scalar | diametral gap, negative for interference |

## Interpretation

Checks size only. Mesh diameters fit the vertices. Give the nominal explicitly for production checks.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `W_ESTIMATE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai fit.check --json -` send just `params` on stdin.

```json
{
  "op": "fit.check",
  "params": {
    "hole": "fixture:tube:id_mm=10::tube.inner",
    "nominal_mm": 10,
    "shaft": "fixture:cylinder:r_mm=4.996::cylinder.wall"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 2e-09
  },
  "checks": {
    "cols": [
      "id",
      "status",
      "value",
      "limit",
      "margin"
    ],
    "rows": [
      [
        "fit.hole_ok",
        "pass",
        true,
        true,
        null
      ],
      [
        "fit.shaft_ok",
        "pass",
        true,
        true,
        null
      ]
    ]
  },
  "data": {
    "clearance_mm": 0.008,
    "hole_d_mm": 10,
    "hole_ok": true,
    "nominal_mm": 10,
    "shaft_d_mm": 9.992,
    "shaft_ok": true
  },
  "method": "estimate",
  "ok": true,
  "op": "fit.check@1.0.0",
  "summary": "10 H7/g6 gap 0.008 mm, hole ok, shaft ok",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `clearance_mm` | 0.008 | 1e-06 |

## Verification

- [`tests/ops/fit/test_check.py::test_conforming`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fit/test_check.py)

[Related operations](../capabilities.md#fit) · [Agent guide](../agent-guide.md) · `cadforai describe fit.check --format json`
