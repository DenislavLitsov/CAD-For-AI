# calc.bolt

Estimate metric bolt preload and axial proof utilisation with T = K F d.

**Beta** · version 1.1.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `size` | `str` | required | metric thread, e.g. M6 or M6x1. |
| `pitch_mm` | `float mm >0 \| None` | `null` | optional pitch, defaults to coarse. |
| `grade` | `str` | `"8.8"` | property class in bolt_grades. |
| `torque_nmm` | `float nmm \| None` | `null` | applied torque. |
| `preload_n` | `float n \| None` | `null` | target preload instead of torque. |
| `k_factor` | `float` | `0.2` | nut factor for these surfaces. |
| `load_n` | `float n` | `0` | additional axial tension assigned to the bolt. |

Choose at most one of `preload_n`, `torque_nmm`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `stress_area_mm2` | mm2 | scalar | nominal tensile area |
| `preload_n` | n | scalar | initial tension |
| `torque_nmm` | nmm | scalar | tightening torque |
| `proof_load_n` | n | scalar | tensile proof load |
| `proof_stress_mpa` | mpa | scalar | proof stress taken from the selected grade and diameter band |
| `axial_stress_mpa` | mpa | scalar | preload plus the assigned axial load divided by tensile area |
| `proof_margin_n` | n | scalar | proof load less preload and the assigned additional tension |
| `utilisation_ratio` | ratio | scalar | preload plus axial load / proof |

## Interpretation

Static axial estimate. It omits torsion, joint stiffness, fatigue and scatter in the nut factor.

[Diagnostics](../errors.md) include `E_PARAM_MISSING`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_SCHEMA_INVALID`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai calc.bolt --json -` send just `params` on stdin.

```json
{
  "op": "calc.bolt",
  "params": {
    "size": "M6",
    "torque_nmm": 10000
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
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
        "calc.utilisation_ratio",
        "pass",
        0.714,
        1,
        0.286
      ]
    ]
  },
  "data": {
    "axial_stress_mpa": 414.11,
    "preload_n": 8333.33,
    "proof_load_n": 11671.56,
    "proof_margin_n": 3338.22,
    "proof_stress_mpa": 580,
    "stress_area_mm2": 20.123,
    "torque_nmm": 10000,
    "utilisation_ratio": 0.714
  },
  "method": "estimate",
  "ok": true,
  "op": "calc.bolt@1.1.0",
  "summary": "PASS calc.utilisation_ratio 0.714 ratio",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `preload_n` | 8333.333 | 0.01 |
| `stress_area_mm2` | 20.12 | 0.01 |

## Example 2

The assigned bolt tension exceeds the proof load. Inspect the negative proof margin.

Pass this object to the MCP tool `cad_call`. For `cadforai calc.bolt --json -` send just `params` on stdin.

```json
{
  "op": "calc.bolt",
  "params": {
    "grade": "8.8",
    "load_n": 10000,
    "preload_n": 12000,
    "size": "M8"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `torque_nmm` | 19200 | 1e-06 |
| `proof_stress_mpa` | 580 | 0 |

## Verification

- [`tests/ops/calc/test_mechanical.py::test_bolt`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical.py)
- [`tests/ops/calc/test_mechanical.py::test_bolt_table_override`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical.py)
- [`tests/ops/calc/test_reference_models.py::test_bolt_at_proof_limit`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_reference_models.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.bolt --format json`
