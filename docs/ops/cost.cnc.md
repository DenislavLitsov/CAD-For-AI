# cost.cnc

Cost of a CNC job: setup plus machining time.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `machine` | `ProfileRef` | required | machine profile. |
| `rate_money_per_h` | `float money_per_h` | required | machine rate. |
| `setup_money` | `float money` | required | fixed setup cost. |
| `time_h` | `float h \| None` | `null` | machining time when known (from a toolpath); else estimated. |
| `stock_extra_mm` | `float mm >=0` | `1.0` | allowance on each side of the bounding stock. |
| `feed_mm_s` | `float mm_s \| None` | `null` | mean estimating feed. Default one quarter of machine feed. |
| `cut_width_mm` | `float mm >0` | `2.0` | effective engagement width. |
| `cut_depth_mm` | `float mm >0` | `1.0` | effective depth per roughing pass. |
| `finish_step_mm` | `float mm >0` | `2.0` | spacing between assumed finishing paths. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `currency` | str | scalar | configured three-letter currency |
| `estimated` | bool | scalar | at least one derived quantity |
| `basis` | table | table | quantity and its source |
| `setup_money` | money | scalar | fixed setup cost |
| `machine_money` | money | scalar | cycle time cost |
| `stock_mm3` | mm3 | scalar | assumed stock volume |
| `stock_extra_mm` | mm | scalar | allowance per side |
| `removed_mm3` | mm3 | scalar | estimated removed volume |
| `rough_path_mm` | mm | scalar | estimated cutting distance for roughing |
| `finish_path_mm` | mm | scalar | estimated finishing distance |
| `feed_mm_s` | mm_s | scalar | mean estimating feed |
| `cut_width_mm` | mm | scalar | effective engagement width |
| `cut_depth_mm` | mm | scalar | depth per roughing pass |
| `finish_step_mm` | mm | scalar | spacing of finishing passes |
| `cost_money` | money | scalar | setup plus machine time |
| `time_h` | h | scalar | machining time |

## Interpretation

Estimates roughing from a bounding box plus stock and finishing from surface area. Defaults are illustrative.
Supply time_h for a measured cycle. No rapid, change, material or labor costs are added.
Derived quantities warn W_ESTIMATE. Prices use the configured currency.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PROFILE_INVALID`, `E_KERNEL_MISMATCH`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`, `E_PARAM_CONFLICT`, `W_ESTIMATE`.

## Example 1

a 2 h job at 60 per h plus 10 setup: 2 x 60 + 10 = 130

Pass this object to the MCP tool `cad_call`. For `cadforai cost.cnc --json -` send just `params` on stdin.

```json
{
  "op": "cost.cnc",
  "params": {
    "machine": "machine:cnc_3axis_generic",
    "model": "fixture:cube",
    "rate_money_per_h": 60,
    "setup_money": 10,
    "time_h": 2
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "basis": {
      "cols": [
        "quantity",
        "source"
      ],
      "rows": [
        [
          "time_h",
          "supplied"
        ]
      ]
    },
    "cost_money": 130,
    "currency": "USD",
    "estimated": false,
    "machine_money": 120,
    "setup_money": 10,
    "time_h": 2
  },
  "method": "analytic",
  "ok": true,
  "op": "cost.cnc@1.0.0",
  "summary": "USD 130 using supplied quantities",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `cost_money` | 130.0 | 1.3e-07 |
| `time_h` | 2.0 | 2e-09 |

## Example 2

A 12 mm stock cube leaves 728 mm3 to remove. At 10 mm/s the estimated 664 mm path takes 66.4 s.

Pass this object to the MCP tool `cad_call`. For `cadforai cost.cnc --json -` send just `params` on stdin.

```json
{
  "op": "cost.cnc",
  "params": {
    "feed_mm_s": 10,
    "machine": "machine:cnc_3axis_generic",
    "model": "fixture:cube",
    "rate_money_per_h": 60,
    "setup_money": 10,
    "stock_extra_mm": 1
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `stock_mm3` | 1728 | 1e-06 |
| `removed_mm3` | 728 | 1e-06 |
| `rough_path_mm` | 364 | 1e-06 |
| `finish_path_mm` | 300 | 1e-06 |
| `cost_money` | 11.10666667 | 1e-07 |

## Verification

- [`tests/ops/cost/test_manufacturing.py::test_supplied`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cost/test_manufacturing.py)
- [`tests/ops/cost/test_manufacturing.py::test_cnc`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cost/test_manufacturing.py)

[Related operations](../capabilities.md#cost) · [Agent guide](../agent-guide.md) · `cadforai describe cost.cnc --format json`
