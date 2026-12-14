# design.optimize

Minimise an objective over several pipeline vars subject to constraints.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `pipeline` | `str` | required | a *.cadforai.json\|yaml file of the workspace, or the pipeline as JSON text. |
| `vars` | `dict` | required | var -> [low, high] bounds of the design vars. |
| `objective` | `str` | required | an expression over one run to minimise, e.g. "mass.mass_g" or "vars.h_mm ** 2". |
| `constraints` | `list[str]` | `[]` | expressions that must hold, e.g. "beam.max_deflection_mm <= 2". |
| `max_evals` | `int` | `50` | the most pipeline runs. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `best` | factor | map | the vars at the optimum, var -> value |
| `value` | factor | scalar | the objective at the optimum |
| `evaluations` | table | table | every run: <vars> objective feasible |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

square section mass ~ h^2; F L^3 / (3 E h^4/12) = 2 with L100, E2000, F10 -> h^4 = 1e4, h 10

```json
{
  "expect": {
    "best.h_mm": [
      10.0,
      0.001
    ]
  },
  "params": {
    "constraints": [
      "beam.max_deflection_mm <= 2"
    ],
    "max_evals": 50,
    "objective": "vars.h_mm ** 2",
    "pipeline": "{\"cadforai\": 1, \"name\": \"cantilever\", \"vars\": {\"h_mm\": 10}, \"steps\": {\"beam\": {\"op\": \"calc.beam\", \"with\": {\"case\": \"cantilever_end\", \"length_mm\": 100, \"load_n\": 10, \"e_mpa\": 2000, \"i_mm4\": \"=vars.h_mm ** 4 / 12\", \"c_mm\": \"=vars.h_mm / 2\"}}}}",
    "vars": {
      "h_mm": [
        1.0,
        20.0
      ]
    }
  }
}
```

[Related operations](../capabilities.md#design) · [Agent guide](../agent-guide.md) · `cadforai describe design.optimize --format json`
