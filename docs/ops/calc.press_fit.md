# calc.press_fit

Calculate elastic press-fit pressure and separate axial and torque limits.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `shaft_d_mm` | `float mm >0` | required | nominal contact diameter. |
| `hub_od_mm` | `float mm >0` | required | hub outside diameter. |
| `interference_mm` | `float mm >0` | required | diametral interference. |
| `length_mm` | `float mm >0` | required | contact length. |
| `e_shaft_mpa` | `float mpa` | required | shaft Young's modulus. |
| `e_hub_mpa` | `float mpa` | required | hub Young's modulus. |
| `poisson_shaft_ratio` | `float ratio` | `0.3` | shaft Poisson ratio. |
| `poisson_hub_ratio` | `float ratio` | `0.3` | hub Poisson ratio. |
| `friction_ratio` | `float ratio` | `0.15` | static friction coefficient. |
| `shaft_id_mm` | `float mm >=0` | `0` | shaft bore, zero for solid. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `pressure_mpa` | mpa | scalar | interface pressure |
| `hub_hoop_stress_mpa` | mpa | scalar | tensile stress at bore |
| `holding_force_n` | n | scalar | axial friction limit |
| `holding_torque_nmm` | nmm | scalar | torsional friction limit |

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai calc.press_fit --json -` send just `params` on stdin.

```json
{
  "op": "calc.press_fit",
  "params": {
    "e_hub_mpa": 210000,
    "e_shaft_mpa": 210000,
    "hub_od_mm": 40,
    "interference_mm": 0.02,
    "length_mm": 10,
    "shaft_d_mm": 20
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-10
  },
  "data": {
    "holding_force_n": 7422.01,
    "holding_torque_nmm": 74220.13,
    "hub_hoop_stress_mpa": 131.25,
    "pressure_mpa": 78.75
  },
  "method": "analytic",
  "ok": true,
  "op": "calc.press_fit@1.0.0",
  "summary": "pressure_mpa 78.75, holding_force_n 7422.01, hub_hoop_stress_mpa 131.25"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `pressure_mpa` | 78.75 | 1e-08 |

## Verification

- [`tests/ops/calc/test_mechanical.py::test_press_fit`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.press_fit --format json`
