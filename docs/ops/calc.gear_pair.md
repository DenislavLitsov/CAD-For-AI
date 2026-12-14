# calc.gear_pair

Estimate unshifted full-depth spur gear geometry and optional tooth stress.

**Beta** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `module_mm` | `float mm >0` | required | transverse module. |
| `teeth_1` | `int` | required | driving gear teeth. |
| `teeth_2` | `int` | required | driven gear teeth. |
| `width_mm` | `float mm >0` | required | effective face width. |
| `pressure_deg` | `float deg` | `20` | pressure angle. |
| `torque_nmm` | `float nmm \| None` | `null` | gear one torque, requires 20 degrees and 12+ teeth. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `center_distance_mm` | mm | scalar | shaft spacing |
| `ratio` | factor | scalar | teeth_2 / teeth_1 |
| `contact_ratio` | ratio | scalar | transverse contact ratio |
| `pitch_d1_mm` | mm | scalar | gear one pitch diameter |
| `pitch_d2_mm` | mm | scalar | gear two pitch diameter |
| `lewis_stress_mpa` | mpa | scalar | larger tooth bending stress, null without torque |

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_CONFLICT`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai calc.gear_pair --json -` send just `params` on stdin.

```json
{
  "op": "calc.gear_pair",
  "params": {
    "module_mm": 2,
    "teeth_1": 20,
    "teeth_2": 40,
    "torque_nmm": 1000,
    "width_mm": 10
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "center_distance_mm": 60,
    "contact_ratio": 1.6352,
    "lewis_stress_mpa": 7.76,
    "pitch_d1_mm": 40,
    "pitch_d2_mm": 80,
    "ratio": 2
  },
  "method": "estimate",
  "ok": true,
  "op": "calc.gear_pair@1.0.0",
  "summary": "center_distance_mm 60, contact_ratio 1.6352, ratio 2"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `center_distance_mm` | 60 | 1e-08 |
| `contact_ratio` | 1.6352 | 0.0001 |

## Verification

- [`tests/ops/calc/test_mechanical.py::test_spur_pair`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.gear_pair --format json`
