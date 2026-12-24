# check.rules

Run a rule pack (data/rules/<pack>.json) against a model: one check per rule.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | the model to check. |
| `pack` | `str` | required | the rule pack name, e.g. fdm.basic or cnc.shop_basic (workspace cadforai_profiles/rules/ first). |
| `profile` | `ProfileRef \| None` | `null` | a profile passed to each rule's op under its kind's name (printer, machine, molding, ...). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `rules` | table | table | per rule: id status value limit |
| `failed` | count | scalar | rules that fail |

## Interpretation

A pack is {"rules": name, "version", "checks": [{"id", "op", "with", "assert", "sev", "why"}]}; each op
runs once per distinct with; inside the op's accuracy band a rule is near (warn). An assertion naming a
metric its op does not return is E_EXPR_INVALID; an op or a limit that cannot be evaluated fails with its
error code as value.

[Diagnostics](../errors.md) include `E_REF_NOT_FOUND`, `E_SCHEMA_INVALID`, `E_EXPR_INVALID`, `E_PARAM_RANGE`.

## Example 1

the generic FDM rules on a 10 mm cube standing on the bed: every rule passes

Pass this object to the MCP tool `cad_call`. For `cadforai check.rules --json -` send just `params` on stdin.

```json
{
  "op": "check.rules",
  "params": {
    "model": "fixture:cube",
    "pack": "fdm.basic"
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
        "rules.islands",
        "pass",
        0,
        0,
        0
      ],
      [
        "rules.on_bed",
        "pass",
        0,
        0,
        0
      ],
      [
        "rules.fits_bed",
        "pass",
        true,
        true,
        null
      ],
      [
        "rules.thin_1line",
        "pass",
        0,
        0,
        0
      ],
      [
        "rules.z_gap",
        "pass",
        true,
        true,
        null
      ],
      [
        "rules.overhang",
        "pass",
        0,
        0,
        0
      ],
      [
        "rules.thin_2lines",
        "pass",
        0,
        0,
        0
      ],
      [
        "rules.neck_fill",
        "pass",
        true,
        true,
        null
      ],
      [
        "rules.bridge",
        "pass",
        true,
        true,
        null
      ]
    ]
  },
  "data": {
    "failed": 0,
    "rules": {
      "cols": [
        "id",
        "status",
        "value",
        "limit"
      ],
      "rows": [
        [
          "islands",
          "pass",
          0,
          0
        ],
        [
          "on_bed",
          "pass",
          0,
          0
        ],
        [
          "fits_bed",
          "pass",
          true,
          true
        ],
        [
          "thin_1line",
          "pass",
          0,
          0
        ],
        [
          "z_gap",
          "pass",
          true,
          true
        ],
        [
          "overhang",
          "pass",
          0,
          0
        ],
        [
          "thin_2lines",
          "pass",
          0,
          0
        ],
        [
          "neck_fill",
          "pass",
          true,
          true
        ],
        [
          "bridge",
          "pass",
          true,
          true
        ]
      ]
    }
  },
  "method": "analytic",
  "ok": true,
  "op": "check.rules@1.0.0",
  "summary": "PASS rules.islands 0, rules.on_bed 0, rules.fits_bed True",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `failed` | 0 | 0 |

## Verification

- [`tests/ops/check/test_rules.py::test_pack_rules_pass_and_fail`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_rules.py)
- [`tests/ops/check/test_rules.py::test_rule_ops_run_once_with_profile`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_rules.py)
- [`tests/ops/check/test_rules.py::test_unknown_pack`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_rules.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.rules --format json`
