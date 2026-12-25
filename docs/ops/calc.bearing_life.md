# calc.bearing_life

Estimate the basic L10 rating life of a rolling bearing.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `c_n` | `float n` | required | basic dynamic load rating (cr_n of std.bearing). |
| `p_n` | `float n` | required | equivalent dynamic bearing load. |
| `speed_rpm` | `float rpm` | required | constant rotational speed. |
| `kind` | `ball\|roller` | `"ball"` | ball or roller bearing, determining the life exponent. |
| `required_life_h` | `float h \| None` | `null` | optional minimum basic rating life. |
| `c0_n` | `float n \| None` | `null` | basic static load rating (c0r_n of std.bearing). A load above it dents the raceway for good. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `exponent` | factor | scalar | power on the load ratio |
| `reliability_pct` | pct | scalar | reliability basis for L10 |
| `l10_rev` | count | scalar | basic rating life in revolutions |
| `l10_h` | h | scalar | basic rating life at the given constant speed |

## Interpretation

Constant equivalent load and speed. Basic rating life at 90 percent reliability.
The formula holds up to half of c_n and up to c0_n. Above that the verdict is incomplete.
Lubrication, contamination, preload and installation are outside this calculation.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_MISSING`, `W_ESTIMATE`.

## Example 1

ball bearing life = (10000/2000)^3 million revolutions, divided by 60 x 1000 rev/h

Pass this object to the MCP tool `cad_call`. For `cadforai calc.bearing_life --json -` send just `params` on stdin.

```json
{
  "op": "calc.bearing_life",
  "params": {
    "c_n": 10000,
    "p_n": 2000,
    "speed_rpm": 1000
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
    "exponent": 3,
    "l10_h": 2083.333,
    "l10_rev": 125000000,
    "reliability_pct": 90
  },
  "method": "analytic",
  "ok": true,
  "op": "calc.bearing_life@1.0.0",
  "summary": "l10_rev 125000000, l10_h 2083.333, exponent 3"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `l10_rev` | 125000000 | 125.0 |
| `l10_h` | 2083.333333333 | 0.020833333333330005 |

## Verification

- [`tests/ops/calc/test_service.py::test_bearing`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_service.py)
- [`tests/ops/calc/test_service.py::test_the_life_formula_ends_at_half_of_the_dynamic_rating`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_service.py)
- [`tests/ops/calc/test_service.py::test_a_load_above_the_static_rating_is_no_pass`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_service.py)
- [`tests/ops/calc/test_service.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_service.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.bearing_life --format json`
