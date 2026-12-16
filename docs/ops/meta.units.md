# meta.units

Read a quantity such as '0.25 in' in its internal unit, or in the unit `to`.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `value` | `str` | required | '0.25 in', '30deg', '2 kN', '300 K'; a dimension ('length'), a unit or '?' lists spellings. |
| `to` | `str \| None` | `null` | a unit symbol (mm, n_per_mm) or spelling (in, kN, psi); default the internal unit. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `value` | factor | scalar | the quantity in the target unit |
| `value_text` | str | scalar | value with 7 significant digits |
| `unit` | str | scalar | the target unit (to, else the internal unit) |
| `canonical_value` | factor | scalar | the quantity in the internal unit of its dimension |
| `canonical_unit` | str | scalar | the internal unit symbol (mm, deg, g, n, mpa, ...) |
| `dimension` | str | scalar | length, angle, mass, force, pressure, ... |
| `units` | table | table | dimension, unit and spellings, when value names no quantity |

## Interpretation

Envelopes round value to 4 significant digits; value_text has 7. A spelling of two dimensions is read
in the dimension of to (N*mm: torque, else energy).

[Diagnostics](../errors.md) include `E_UNIT_UNKNOWN`, `E_UNIT_DIMENSION`, `E_PARAM_TYPE`.

## Example 1

0.25 x 25.4 = 6.35 mm

Pass this object to the MCP tool `cad_call`. For `cadforai meta.units --json -` send just `params` on stdin.

```json
{
  "op": "meta.units",
  "params": {
    "value": "0.25 in"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-12
  },
  "data": {
    "canonical_unit": "mm",
    "canonical_value": 6.35,
    "dimension": "length",
    "unit": "mm",
    "value": 6.35,
    "value_text": "6.35"
  },
  "method": "analytic",
  "ok": true,
  "op": "meta.units@1.0.0",
  "summary": "0.25 in = 6.35 mm (length)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `canonical_value` | 6.35 | 1e-09 |

## Example 2

the spellings of torque: N*mm Nmm N*m Nm lbf*in (internal nmm)

Pass this object to the MCP tool `cad_call`. For `cadforai meta.units --json -` send just `params` on stdin.

```json
{
  "op": "meta.units",
  "params": {
    "value": "torque"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `canonical_unit` | nmm | 0 |
| `dimension` | torque | 0 |

## Verification

- [`tests/ops/meta/test_units.py::test_inch_to_mm`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/meta/test_units.py)
- [`tests/ops/meta/test_units.py::test_named_target_units`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/meta/test_units.py)
- [`tests/ops/meta/test_units.py::test_temperature_offsets`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/meta/test_units.py)
- [`tests/ops/meta/test_units.py::test_spelling_of_two_dimensions`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/meta/test_units.py)
- [`tests/ops/meta/test_units.py::test_listing`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/meta/test_units.py)

[Related operations](../capabilities.md#meta) · [Agent guide](../agent-guide.md) · `cadforai describe meta.units --format json`
