# calc.expr

Evaluate a bounded formula with unit literals, names and math functions.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `expr` | `str` | required | e.g. pi * (d/2)**2, 1in + 3mm or within(x, 2, 0.1). |
| `vars` | `dict \| None` | `null` | JSON values addressed by name or vars.name. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `value` | factor | scalar | evaluated expression in internal units |

## Interpretation

Literals convert to internal units. No dimensional analysis. Trig takes radians.

[Diagnostics](../errors.md) include `E_EXPR_INVALID`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai calc.expr --json -` send just `params` on stdin.

```json
{
  "op": "calc.expr",
  "params": {
    "expr": "1in + vars.gap",
    "vars": {
      "gap": 0.6
    }
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "value": 26
  },
  "method": "analytic",
  "ok": true,
  "op": "calc.expr@1.0.0",
  "summary": "value 26"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `value` | 26 | 1e-08 |

## Verification

- [`tests/ops/calc/test_formulas.py::test_expr`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_formulas.py)
- [`tests/ops/calc/test_formulas.py::test_invalid_expression`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_formulas.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.expr --format json`
