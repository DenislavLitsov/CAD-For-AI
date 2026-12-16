# calc.spring

Estimate linear rate and Wahl-corrected shear for a compression spring.

**Stable** · version 1.1.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `wire_d_mm` | `float mm >0` | required | round wire diameter. |
| `mean_d_mm` | `float mm >0` | required | coil centerline diameter. |
| `active_coils` | `float` | required | turns that deflect. |
| `free_length_mm` | `float mm >0` | required | unloaded length. |
| `g_mpa` | `float mpa \| None` | `null` | shear modulus. |
| `material` | `ProfileRef \| None` | `null` | profile instead of g_mpa. |
| `ends` | `closed_ground\|closed\|open` | `"closed_ground"` | end treatment at both ends. |
| `compression_mm` | `float mm >=0` | `0` | shortening from free height, up to and including the theoretical bind limit. |

Choose at most one of `g_mpa`, `material`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `rate_n_per_mm` | n_per_mm | scalar | linear spring rate |
| `solid_length_mm` | mm | scalar | height at coil bind |
| `index_ratio` | ratio | scalar | mean coil diameter / wire diameter |
| `wahl_ratio` | ratio | scalar | Wahl stress factor |
| `stress_at_solid_mpa` | mpa | scalar | corrected shear at coil bind |
| `working_length_mm` | mm | scalar | spring height at the supplied compression |
| `remaining_travel_mm` | mm | scalar | distance to coil bind |
| `working_force_n` | n | scalar | linear spring force at the supplied compression |
| `working_stress_mpa` | mpa | scalar | corrected shear at the supplied compression |

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PROFILE_INVALID`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai calc.spring --json -` send just `params` on stdin.

```json
{
  "op": "calc.spring",
  "params": {
    "active_coils": 10,
    "free_length_mm": 20,
    "g_mpa": 79300,
    "mean_d_mm": 10,
    "wire_d_mm": 1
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
    "index_ratio": 10,
    "rate_n_per_mm": 0.9912,
    "remaining_travel_mm": 8,
    "solid_length_mm": 12,
    "stress_at_solid_mpa": 231.18,
    "wahl_ratio": 1.1448,
    "working_force_n": 0,
    "working_length_mm": 20,
    "working_stress_mpa": 0
  },
  "method": "analytic",
  "ok": true,
  "op": "calc.spring@1.1.0",
  "summary": "rate_n_per_mm 0.9912, stress_at_solid_mpa 231.18, working_force_n 0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `rate_n_per_mm` | 0.99125 | 1e-08 |
| `stress_at_solid_mpa` | 231.183 | 0.001 |

## Example 2

Use the same geometry and shortening with std.spring to check space in an assembly.

Pass this object to the MCP tool `cad_call`. For `cadforai calc.spring --json -` send just `params` on stdin.

```json
{
  "op": "calc.spring",
  "params": {
    "active_coils": 10,
    "compression_mm": 3,
    "free_length_mm": 20,
    "g_mpa": 79300,
    "mean_d_mm": 10,
    "wire_d_mm": 1
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `working_length_mm` | 17 | 0 |
| `working_force_n` | 2.97375 | 1e-08 |
| `remaining_travel_mm` | 5 | 0 |

## Verification

- [`tests/ops/calc/test_mechanical.py::test_spring`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical.py)
- [`tests/ops/calc/test_mechanical_envelopes.py::test_installed_spring_height_and_force_against_coil_count`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical_envelopes.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.spring --format json`
