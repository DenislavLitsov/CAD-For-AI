# calc.weld

Calculate the throat and mean shear stress of a straight weld.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `kind` | `fillet\|butt` | required | equal-leg fillet or full-penetration butt weld. |
| `leg_mm` | `float mm >0` | required | fillet leg or joined thickness for a butt weld. |
| `length_mm` | `float mm >0` | required | effective loaded length. |
| `load_n` | `float n` | required | total shear force. |
| `allowable_mpa` | `float mpa \| None` | `null` | optional effective allowable shear stress. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `throat_area_mm2` | mm2 | scalar | effective throat area |
| `utilisation_ratio` | ratio | scalar | mean shear relative to the specified allowable, otherwise null |
| `throat_mm` | mm | scalar | effective throat of the weld |
| `shear_stress_mpa` | mpa | scalar | average shear stress on the throat area |

## Interpretation

One straight weld subject to direct shear. Use the effective loaded length only.
Excludes eccentricity, fatigue, weld defects and code-specific reductions.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_MISSING`.

## Example 1

equal legs give throat a = 5 / sqrt(2) mm and shear stress 10000 / (100 a) MPa

Pass this object to the MCP tool `cad_call`. For `cadforai calc.weld --json -` send just `params` on stdin.

```json
{
  "op": "calc.weld",
  "params": {
    "kind": "fillet",
    "leg_mm": 5,
    "length_mm": 100,
    "load_n": 10000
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
    "shear_stress_mpa": 28.28,
    "throat_area_mm2": 353.553,
    "throat_mm": 3.536,
    "utilisation_ratio": null
  },
  "method": "analytic",
  "ok": true,
  "op": "calc.weld@1.0.0",
  "summary": "throat_mm 3.536, shear_stress_mpa 28.28, throat_area_mm2 353.553"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `throat_mm` | 3.53553390593 | 0.000353553390593 |
| `shear_stress_mpa` | 28.2842712475 | 0.0028284271247500004 |

## Verification

- [`tests/ops/calc/test_service.py::test_weld`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_service.py)
- [`tests/ops/calc/test_service.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_service.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.weld --format json`
