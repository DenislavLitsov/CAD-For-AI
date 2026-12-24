# calc.beam

Compute elastic beam bending, shear and slope with small deflections.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `case` | `cantilever_end\|cantilever_udl\|simple_center\|simple_udl\|fixed_center\|fixed_udl` | required | supports and load pattern. |
| `length_mm` | `float mm >0` | required | span. |
| `load_n` | `float n \| None` | `null` | point force. |
| `w_n_per_mm` | `float n_per_mm \| None` | `null` | uniform line load for udl cases. |
| `e_mpa` | `float mpa \| None` | `null` | Young's modulus. |
| `material` | `ProfileRef \| None` | `null` | profile instead of e_mpa. |
| `i_mm4` | `float mm4 \| None` | `null` | bending second moment. |
| `c_mm` | `float mm \| None` | `null` | extreme fiber distance with i_mm4. |
| `section` | `dict \| None` | `null` | calc.section inputs for x bending instead of i_mm4,c_mm. |

Choose at most one of `load_n`, `w_n_per_mm`.

Choose at most one of `e_mpa`, `material`.

Choose at most one of `i_mm4`, `section`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `max_deflection_mm` | mm | scalar | peak displacement magnitude |
| `max_moment_nmm` | nmm | scalar | largest absolute bending moment |
| `max_stress_mpa` | mpa | scalar | peak bending stress |
| `max_shear_n` | n | scalar | largest shear force |
| `end_slope_deg` | deg | scalar | free end or support rotation |

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_MISSING`, `E_PARAM_CONFLICT`, `E_PROFILE_INVALID`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai calc.beam --json -` send just `params` on stdin.

```json
{
  "op": "calc.beam",
  "params": {
    "case": "cantilever_end",
    "e_mpa": 2000,
    "length_mm": 100,
    "load_n": 10,
    "section": {
      "b_mm": 10,
      "h_mm": 10,
      "shape": "rect"
    }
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
    "end_slope_deg": 1.719,
    "max_deflection_mm": 2,
    "max_moment_nmm": 1000,
    "max_shear_n": 10,
    "max_stress_mpa": 6
  },
  "method": "analytic",
  "ok": true,
  "op": "calc.beam@1.0.0",
  "summary": "max_deflection_mm 2, max_stress_mpa 6, max_moment_nmm 1000"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `max_deflection_mm` | 2 | 1e-08 |
| `max_stress_mpa` | 6 | 1e-08 |

## Verification

- [`tests/ops/calc/test_sections.py::test_beam_cases`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_sections.py)
- [`tests/ops/calc/test_sections.py::test_cantilever`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_sections.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.beam --format json`
