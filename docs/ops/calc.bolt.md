# calc.bolt

Estimate metric bolt preload and axial proof utilisation with T = K F d.

**Stable** · version 1.3.0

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
| `k_factor_range` | `tuple[float, float] \| None` | `null` | optional low and high nut factors enclosing k_factor. |
| `torque_range_nmm` | `tuple[float, float] nmm \| None` | `null` | independent applied torque bounds enclosing torque_nmm. Omit for target preload. |
| `min_preload_n` | `float n \| None` | `null` | optional minimum initial bolt tension required across all supplied ranges. |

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
| `preload_range_n` | n | vec2 | least and greatest preload across torque and nut factor ranges |
| `torque_range_nmm` | nmm | vec2 | applied torque range or torque needed for a target preload |
| `worst_utilisation_ratio` | ratio | scalar | greatest tension / proof across supplied ranges |
| `min_proof_margin_n` | n | scalar | smallest axial proof margin across supplied ranges |
| `preload_margin_n` | n | scalar | lowest initial preload minus the requested minimum |

## Interpretation

Static axial estimate. It omits torsion, joint stiffness, preload loss and fatigue.
Check actual torque and friction for the joint. The initial preload is not the residual clamp force.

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
  "op": "calc.bolt@1.3.0",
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

## Example 3

At fixed torque the low nut factor can exceed proof despite an acceptable nominal load.

Pass this object to the MCP tool `cad_call`. For `cadforai calc.bolt --json -` send just `params` on stdin.

```json
{
  "op": "calc.bolt",
  "params": {
    "k_factor_range": [
      0.12,
      0.25
    ],
    "size": "M6",
    "torque_nmm": 9000
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `preload_n` | 7500 | 1e-08 |
| `preload_range_n[0]` | 6000 | 1e-08 |
| `preload_range_n[1]` | 12500 | 1e-08 |

## Example 4

The nominal preload is enough, but the low torque and high nut factor miss the target.

Pass this object to the MCP tool `cad_call`. For `cadforai calc.bolt --json -` send just `params` on stdin.

```json
{
  "op": "calc.bolt",
  "params": {
    "k_factor_range": [
      0.15,
      0.25
    ],
    "min_preload_n": 4000,
    "size": "M6",
    "torque_nmm": 6000,
    "torque_range_nmm": [
      5400,
      6600
    ]
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `preload_range_n[0]` | 3600 | 1e-08 |
| `preload_margin_n` | -400 | 1e-08 |

## Verification

- [`tests/ops/calc/test_mechanical.py::test_bolt`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical.py)
- [`tests/ops/calc/test_mechanical.py::test_bolt_table_override`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical.py)
- [`tests/ops/calc/test_reference_models.py::test_bolt_at_proof_limit`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_reference_models.py)
- [`tests/ops/calc/test_mechanical_envelopes.py::test_nut_factor_range_matches_actual_fastener_and_independent_cases`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_mechanical_envelopes.py)
- [`tests/ops/calc/test_design_limits.py::test_torque_and_friction_extrema`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_design_limits.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.bolt --format json`
