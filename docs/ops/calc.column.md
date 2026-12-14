# calc.column

Estimate ideal concentric buckling load with the Johnson-Euler transition.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `length_mm` | `float mm >0` | required | unbraced length. |
| `i_mm4` | `float mm4` | required | least second moment. |
| `area_mm2` | `float mm2` | required | section area. |
| `k_factor` | `float` | `1` | effective length multiplier, 1 for pinned ends. |
| `e_mpa` | `float mpa \| None` | `null` | Young's modulus. |
| `material` | `ProfileRef \| None` | `null` | profile instead of e_mpa. |
| `yield_mpa` | `float mpa \| None` | `null` | compressive yield stress, defaults to profile if available. |

Choose at most one of `e_mpa`, `material`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `euler_load_n` | n | scalar | elastic buckling load |
| `johnson_load_n` | n | scalar | inelastic estimate below transition, else null |
| `critical_load_n` | n | scalar | governing compression load |
| `slenderness` | factor | scalar | effective length / radius of gyration |

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PROFILE_INVALID`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai calc.column --json -` send just `params` on stdin.

```json
{
  "op": "calc.column",
  "params": {
    "area_mm2": 314.159265,
    "i_mm4": 7853.981634,
    "length_mm": 1000,
    "material": "material:steel_generic"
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
    "critical_load_n": 16278.3,
    "euler_load_n": 16278.3,
    "johnson_load_n": null,
    "slenderness": 200
  },
  "method": "analytic",
  "ok": true,
  "op": "calc.column@1.0.0",
  "summary": "critical_load_n 16278.3, slenderness 200, euler_load_n 16278.3"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `euler_load_n` | 16278.3 | 1 |

## Verification

- [`tests/ops/calc/test_sections.py::test_column`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_sections.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.column --format json`
