# calc.fatigue

Estimate a fatigue safety factor from alternating and mean stresses (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `sigma_a_mpa` | `float mpa` | required | alternating stress amplitude. |
| `sigma_m_mpa` | `float mpa` | required | mean stress. |
| `se_mpa` | `float mpa` | required | endurance limit. |
| `uts_mpa` | `float mpa` | required | ultimate tensile strength. |
| `yield_mpa` | `float mpa \| None` | `null` | yield strength, required for Soderberg. |
| `criterion` | `goodman\|gerber\|soderberg` | `"goodman"` | mean-stress correction. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `safety_factor` | factor | scalar | fatigue safety factor under proportional loading |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

Goodman with proportional loading gives 1/n = 100/200 + 100/400 = 3/4

```json
{
  "expect": {
    "safety_factor": [
      1.3333333333333333,
      1e-06
    ]
  },
  "params": {
    "se_mpa": 200,
    "sigma_a_mpa": 100,
    "sigma_m_mpa": 100,
    "uts_mpa": 400
  }
}
```

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.fatigue --format json`
