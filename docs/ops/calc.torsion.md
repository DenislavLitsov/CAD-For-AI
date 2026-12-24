# calc.torsion

Calculate torsional stress and twist for a uniform bar with free warping.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `shape` | `circle\|tube\|rect` | required | solid round, hollow round or solid rectangle. |
| `dims` | `dict` | required | d_mm, od_mm and id_mm, or b_mm and h_mm respectively. |
| `torque_nmm` | `float nmm` | required | applied twisting moment. |
| `g_mpa` | `float mpa` | required | shear modulus. |
| `length_mm` | `float mm >0` | required | loaded length. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `max_shear_mpa` | mpa | scalar | peak shear stress |
| `twist_deg` | deg | scalar | signed twist over the length |
| `j_mm4` | mm4 | scalar | Saint-Venant torsion constant |

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_PARAM_MISSING`, `E_PARAM_UNKNOWN`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai calc.torsion --json -` send just `params` on stdin.

```json
{
  "op": "calc.torsion",
  "params": {
    "dims": {
      "d_mm": 10
    },
    "g_mpa": 79300,
    "length_mm": 100,
    "shape": "circle",
    "torque_nmm": 10000
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-09
  },
  "data": {
    "j_mm4": 981.75,
    "max_shear_mpa": 50.93,
    "twist_deg": 0.736
  },
  "method": "analytic",
  "ok": true,
  "op": "calc.torsion@1.0.0",
  "summary": "max_shear_mpa 50.93, twist_deg 0.736, j_mm4 981.75"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `max_shear_mpa` | 50.93 | 0.01 |
| `twist_deg` | 0.736 | 0.001 |

## Verification

- [`tests/ops/calc/test_sections.py::test_torsion`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_sections.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.torsion --format json`
