# report.card

Run every applicable check of a model in parallel: one verdict, missing evidence named.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | the part or assembly. |
| `process` | `fdm\|sla\|sls\|cnc\|molding\|sheet\|laser` | `"fdm"` | whose check.<process> runs. |
| `asm` | `AsmIn \| None` | `null` | an assembly holding the model. |
| `gcode` | `ToolpathIn \| None` | `null` | the printed toolpath. |
| `run_fe` | `bool` | `false` | run FE for load intents. |
| `profile` | `ProfileRef \| None` | `null` | its min_wall_mm sets the walls limit. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `groups` | table | table | per group call: group op verdict summary |
| `incomplete` | table | table | missing evidence: missing op (the op that supplies it) |
| `checks_run` | count | scalar | op calls the card ran |

## Interpretation

Missing evidence, an op not installed or an unchecked intent is an incomplete row naming its op.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_REF_NOT_FOUND`.

## Example 1

In a fresh project the solid passes but the report lacks toolpath and intent evidence.

Pass this object to the MCP tool `cad_call`. For `cadforai report.card --json -` send just `params` on stdin.

```json
{
  "op": "report.card",
  "params": {
    "model": "fixture:cube",
    "process": "fdm"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "checks_run": 4,
    "groups": {
      "cols": [
        "group",
        "op",
        "verdict",
        "summary"
      ],
      "rows": [
        [
          "validity",
          "check.solid",
          "pass",
          "PASS bodies 1; valid"
        ],
        [
          "process",
          "check.fdm",
          "pass",
          "PASS islands 0; overhang 0 mm2; thin 0/0 mm2 (1/2 lines)"
        ],
        [
          "intent",
          "check.intent",
          "incomplete",
          "INCOMPLETE 0 intents (no intents)"
        ],
        [
          "walls",
          "measure.thickness",
          "pass",
          "vs 0.8 mm: min wall 10.000 mm at cube.bottom, median 10.000 mm; 0 spots below 0.8 mm (ray, 20000..."
        ]
      ]
    },
    "incomplete": {
      "cols": [
        "missing",
        "op"
      ],
      "rows": [
        [
          "toolpath (gcode)",
          "slice.run"
        ],
        [
          "design intents of the model",
          "model.intent"
        ]
      ]
    }
  },
  "method": "sampled",
  "ok": true,
  "op": "report.card@1.0.0",
  "summary": "INCOMPLETE 4 checks; missing: slice.run, model.intent (no intents)",
  "verdict": "incomplete",
  "warn": [
    {
      "code": "W_NO_INTENTS",
      "msg": "intent: the model has no intents (add them with model.intent)"
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `checks_run` | 4 | 0 |
| `groups[0].verdict` | pass | 0 |
| `incomplete[0].op` | slice.run | 0 |

## Verification

- [`tests/ops/report/test_card.py::test_missing_op`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/report/test_card.py)
- [`tests/ops/report/test_card.py::test_walls_near`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/report/test_card.py)
- [`tests/ops/report/test_card.py::test_fdm_without_gcode_lists_slice_run`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/report/test_card.py)
- [`tests/ops/report/test_card.py::test_failing_check_fdm_fails_the_card`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/report/test_card.py)
- [`tests/ops/report/test_card.py::test_groups_run_in_parallel`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/report/test_card.py)
- [`tests/ops/report/test_card.py::test_motion_slice_strength_and_regressions`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/report/test_card.py)

[Related operations](../capabilities.md#report) · [Agent guide](../agent-guide.md) · `cadforai describe report.card --format json`
