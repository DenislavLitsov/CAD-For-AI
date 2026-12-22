# cost.fdm

Cost of an FDM print: filament by mass plus printer time.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep, toolpath.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part. |
| `printer` | `ProfileRef` | required | printer profile. |
| `material` | `ProfileRef` | required | material profile (density_g_cm3). |
| `price_money_per_kg` | `float money_per_kg` | required | filament price. |
| `rate_money_per_h` | `float money_per_h` | required | machine rate. |
| `mass_g` | `float g \| None` | `null` | printed mass when known (from a slice); else estimated. |
| `time_h` | `float h \| None` | `null` | print time when known (from a slice); else estimated. |
| `flow_mm3_s` | `float mm3_s` | `5.0` | mean deposition rate for estimating time. |
| `overhead_ratio` | `float ratio` | `0.25` | additional time divided by extrusion time. |
| `toolpath` | `ToolpathIn \| None` | `null` | whole print job from slice.run or gcode.read. Explicit mass or time takes precedence. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `currency` | str | scalar | configured three-letter currency |
| `estimated` | bool | scalar | at least one derived quantity |
| `basis` | table | table | quantity and its source |
| `material_money` | money | scalar | filament cost |
| `machine_money` | money | scalar | printer time cost |
| `deposited_mm3` | mm3 | scalar | volume of printed material used for an estimate |
| `layers` | count | scalar | sections sampled |
| `layer_mm` | mm | scalar | printer layer height |
| `density_g_cm3` | g_cm3 | scalar | material density |
| `flow_mm3_s` | mm3_s | scalar | assumed extrusion flow |
| `overhead_ratio` | ratio | scalar | time overhead fraction |
| `cost_money` | money | scalar | material plus machine time |
| `mass_g` | g | scalar | printed mass |
| `time_h` | h | scalar | print time |

## Interpretation

A toolpath supplies whole-job G-code extrusion and time estimates for missing inputs. Verify its revision.
Without a toolpath, missing mass uses horizontal sections, perimeter walls, top and bottom skins and profile infill.
Missing time uses deposited volume divided by flow, plus overhead. Supports and waste are excluded.
Derived quantities warn W_ESTIMATE. Prices use the configured currency.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PROFILE_INVALID`, `E_KERNEL_MISMATCH`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`, `E_PARAM_CONFLICT`, `W_ESTIMATE`.

## Example 1

100 g at 25 per kg plus 2 h at 1 per h: 0.1 x 25 + 2 x 1 = 4.5

Pass this object to the MCP tool `cad_call`. For `cadforai cost.fdm --json -` send just `params` on stdin.

```json
{
  "op": "cost.fdm",
  "params": {
    "mass_g": 100,
    "material": "material:pla",
    "model": "fixture:cube",
    "price_money_per_kg": 25,
    "printer": "printer:fdm_generic_0.4",
    "rate_money_per_h": 1,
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
          "mass_g",
          "supplied"
        ],
        [
          "time_h",
          "supplied"
        ]
      ]
    },
    "cost_money": 4.5,
    "currency": "USD",
    "estimated": false,
    "machine_money": 2,
    "mass_g": 100,
    "material_money": 2.5,
    "time_h": 2
  },
  "method": "analytic",
  "ok": true,
  "op": "cost.fdm@1.0.0",
  "summary": "USD 4.5 using supplied quantities",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `cost_money` | 4.5 | 4.500000000000001e-09 |
| `mass_g` | 100.0 | 1.0000000000000001e-07 |
| `time_h` | 2.0 | 2e-09 |

## Example 2

Eight full layers and 42 layers with two walls and 15% infill. Time includes 25% overhead.

Pass this object to the MCP tool `cad_call`. For `cadforai cost.fdm --json -` send just `params` on stdin.

```json
{
  "op": "cost.fdm",
  "params": {
    "flow_mm3_s": 5,
    "material": "material:pla",
    "model": "fixture:cube",
    "overhead_ratio": 0.25,
    "price_money_per_kg": 25,
    "printer": "printer:fdm_generic_0.4",
    "rate_money_per_h": 1
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `layers` | 50 | 0 |
| `deposited_mm3` | 512.854936 | 1e-05 |
| `mass_g` | 0.63594012 | 1e-06 |
| `time_h` | 0.03561493 | 1e-07 |
| `cost_money` | 0.05151343 | 1e-07 |

## Verification

- [`tests/ops/cost/test_manufacturing.py::test_supplied`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cost/test_manufacturing.py)
- [`tests/ops/cost/test_manufacturing.py::test_fdm`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cost/test_manufacturing.py)

[Related operations](../capabilities.md#cost) · [Agent guide](../agent-guide.md) · `cadforai describe cost.fdm --format json`
