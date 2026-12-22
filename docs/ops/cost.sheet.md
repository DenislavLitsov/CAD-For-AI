# cost.sheet

Cost of a sheet part: blank material by mass plus cut length.

**Stable** · version 1.0.0

Requires `brep`.

Accepted model kinds include brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the sheet part. |
| `sheet` | `ProfileRef` | required | sheet profile (thickness_mm, material). |
| `price_money_per_kg` | `float money_per_kg` | required | sheet price. |
| `cut_money_per_m` | `float money_per_m` | required | cutting price per metre of cut. |
| `mass_g` | `float g \| None` | `null` | blank mass when known; else from the flat pattern and the sheet's material. |
| `cut_length_m` | `float m \| None` | `null` | cut length when known; else from the flat pattern's outlines. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `currency` | str | scalar | configured three-letter currency |
| `estimated` | bool | scalar | at least one derived quantity |
| `basis` | table | table | quantity and its source |
| `material_money` | money | scalar | sheet material cost |
| `cutting_money` | money | scalar | cut path cost |
| `blank_area_mm2` | mm2 | scalar | net flat area |
| `thickness_mm` | mm | scalar | sheet thickness |
| `density_g_cm3` | g_cm3 | scalar | material density |
| `cost_money` | money | scalar | blank material plus cutting |
| `mass_g` | g | scalar | blank mass |
| `cut_length_m` | m | scalar | cut path length |

## Interpretation

Uses sheet.from_solid if needed and sheet.unfold to estimate missing net mass or cut length.
Only CUT paths are charged. Piercing and purchased stock scrap need separate allowances.
Derived quantities warn W_ESTIMATE. Prices use the configured currency.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PROFILE_INVALID`, `E_KERNEL_MISMATCH`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`, `E_PARAM_CONFLICT`, `W_ESTIMATE`.

## Example 1

a 1 kg blank at 2 per kg plus 1.5 m of cut at 1 per m: 1 x 2 + 1.5 x 1 = 3.5

Pass this object to the MCP tool `cad_call`. For `cadforai cost.sheet --json -` send just `params` on stdin.

```json
{
  "op": "cost.sheet",
  "params": {
    "cut_length_m": 1.5,
    "cut_money_per_m": 1,
    "mass_g": 1000,
    "model": "fixture:box:x_mm=100,y_mm=100,z_mm=1,kernel=brep",
    "price_money_per_kg": 2,
    "sheet": "sheet:steel_1mm"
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
          "cut_length_m",
          "supplied"
        ]
      ]
    },
    "cost_money": 3.5,
    "currency": "USD",
    "cut_length_m": 1.5,
    "cutting_money": 1.5,
    "estimated": false,
    "mass_g": 1000,
    "material_money": 2
  },
  "method": "analytic",
  "ok": true,
  "op": "cost.sheet@1.0.0",
  "summary": "USD 3.5 using supplied quantities",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `cost_money` | 3.5 | 3.5000000000000003e-09 |
| `mass_g` | 1000.0 | 1.0000000000000002e-06 |
| `cut_length_m` | 1.5 | 1.5000000000000002e-09 |

## Example 2

A 100 mm square of 1 mm steel weighs 78.5 g and has 400 mm of edges to cut.

Pass this object to the MCP tool `cad_call`. For `cadforai cost.sheet --json -` send just `params` on stdin.

```json
{
  "op": "cost.sheet",
  "params": {
    "cut_money_per_m": 1,
    "model": "fixture:box:x_mm=100,y_mm=100,z_mm=1,kernel=brep",
    "price_money_per_kg": 2,
    "sheet": "sheet:steel_1mm"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `blank_area_mm2` | 10000 | 1e-06 |
| `cut_length_m` | 0.4 | 1e-08 |
| `mass_g` | 78.5 | 1e-06 |
| `cost_money` | 0.557 | 1e-08 |

## Verification

- [`tests/ops/cost/test_manufacturing.py::test_supplied`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cost/test_manufacturing.py)
- [`tests/ops/cost/test_manufacturing.py::test_sheet`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cost/test_manufacturing.py)

[Related operations](../capabilities.md#cost) · [Agent guide](../agent-guide.md) · `cadforai describe cost.sheet --format json`
