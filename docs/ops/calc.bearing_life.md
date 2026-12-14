# calc.bearing_life

Estimate the basic L10 rating life of a rolling bearing (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `c_n` | `float n` | required | basic dynamic load rating. |
| `p_n` | `float n` | required | equivalent dynamic bearing load. |
| `speed_rpm` | `float rpm` | required | constant rotational speed. |
| `kind` | `ball\|roller` | `"ball"` | ball or roller bearing, determining the life exponent. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `l10_rev` | count | scalar | basic rating life in revolutions |
| `l10_h` | h | scalar | basic rating life at the given constant speed |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

ball bearing life = (10000/2000)^3 million revolutions, divided by 60 x 1000 rev/h

```json
{
  "expect": {
    "l10_h": [
      2083.333333333,
      1e-05
    ],
    "l10_rev": [
      125000000,
      1e-06
    ]
  },
  "params": {
    "c_n": 10000,
    "p_n": 2000,
    "speed_rpm": 1000
  }
}
```

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.bearing_life --format json`
