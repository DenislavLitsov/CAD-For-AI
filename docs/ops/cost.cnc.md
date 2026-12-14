# cost.cnc

Cost of a CNC job: setup plus machining time.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `machine` | `ProfileRef` | required | machine profile. |
| `rate_money_per_h` | `float money_per_h` | required | machine rate. |
| `setup_money` | `float money` | required | fixed setup cost. |
| `time_h` | `float h \| None` | `null` | machining time when known (from a toolpath); else estimated. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `cost_money` | money | scalar | setup plus machine time |
| `time_h` | h | scalar | machining time |

## Interpretation

An estimated time warns W_ESTIMATE, and method and accuracy say how it was estimated. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a 2 h job at 60 per h plus 10 setup: 2 x 60 + 10 = 130

```json
{
  "expect": {
    "cost_money": [
      130.0,
      1e-09
    ],
    "time_h": [
      2.0,
      1e-09
    ]
  },
  "params": {
    "machine": "machine:cnc_3axis_generic",
    "model": "fixture:cube",
    "rate_money_per_h": 60,
    "setup_money": 10,
    "time_h": 2
  }
}
```

[Related operations](../capabilities.md#cost) · [Agent guide](../agent-guide.md) · `cadforai describe cost.cnc --format json`
