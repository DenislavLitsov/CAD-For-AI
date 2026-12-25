# check.intent

Check every design intent of a model through the ops it compiles to.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | the model (an assembly checks its part intents). |
| `kinds` | `list[str] \| None` | `null` | only these kinds. |
| `gcode` | `ToolpathIn \| None` | `null` | the printed toolpath (solid_zone, no_seam). |
| `run_fe` | `bool` | `false` | run fe.voxel_static for load intents. |
| `asm` | `AsmIn \| None` | `null` | an assembly holding the model (joints). |
| `pose` | `dict[str, float \| str]` | `{}` | joint values on assemblies. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `intents` | table | table | per intent, worst first: intent kind status value limit op |
| `passed` | count | scalar | intents that pass |
| `failed` | count | scalar | intents that fail or could not be evaluated (error) |
| `near` | count | scalar | intents inside the accuracy band |
| `warned` | count | scalar | intents whose sev-warn check does not hold (present when > 0) |
| `unchecked` | count | scalar | intents without the evidence they need (op names the supplier) |
| `measured` | count | scalar | dimension intents without a nominal: value reported only (present when > 0) |
| `reasons` | str | map | by intent, in words: what is wrong, or missing to judge it (present if any) |

## Interpretation

Incomplete when evidence is missing (no FE, no toolpath, an op not installed) or there are no intents
(W_NO_INTENTS). checks lists only what does not pass, or one row that counts the intents when all hold.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_REF_NOT_FOUND`, `E_PARAM_TYPE`, `W_NO_INTENTS`.

## Example 1

the gap passes, the volume exceeds an advisory limit and the outside span has no nominal

Pass this object to the MCP tool `cad_call`. For `cadforai check.intent --json -` send just `params` on stdin.

```json
{
  "op": "check.intent",
  "params": {
    "model": "fixture:review_pair"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06,
    "rel": 1e-09
  },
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
        "intent.bulk",
        "warn",
        2000,
        1900,
        -100
      ]
    ]
  },
  "data": {
    "failed": 0,
    "intents": {
      "cols": [
        "intent",
        "kind",
        "status",
        "value",
        "limit",
        "op"
      ],
      "rows": [
        [
          "bulk",
          "assert",
          "warn",
          2000,
          1900,
          "measure.summary"
        ],
        [
          "spacing",
          "clearance",
          "pass",
          0.5,
          0.3,
          "measure.clearance"
        ],
        [
          "width",
          "dimension",
          "measured",
          20.5,
          null,
          "measure.distance"
        ]
      ]
    },
    "measured": 1,
    "near": 0,
    "passed": 1,
    "unchecked": 0,
    "warned": 1
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "check.intent@1.0.0",
  "summary": "WARN 3 intents: 1 pass, 1 warn, 1 measured (bulk: 2000 mm3 vs 1900 mm3)",
  "verdict": "warn"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `passed` | 1 | 0 |
| `warned` | 1 | 0 |
| `measured` | 1 | 0 |
| `failed` | 0 | 0 |

## Example 2

A model without intents is incomplete even when the number of failures is zero.

Pass this object to the MCP tool `cad_call`. For `cadforai check.intent --json -` send just `params` on stdin.

```json
{
  "op": "check.intent",
  "params": {
    "model": "fixture:cube"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `passed` | 0 | 0 |
| `failed` | 0 | 0 |

## Verification

- [`tests/ops/check/test_intent.py::test_missing_op`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_intent.py)
- [`tests/ops/check/test_intent.py::test_symmetry`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_intent.py)
- [`tests/ops/check/test_intent.py::test_many_intents`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_intent.py)
- [`tests/ops/check/test_intent.py::test_load_intent_without_fe_is_incomplete`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_intent.py)
- [`tests/ops/check/test_intent.py::test_no_intents_names_pip_hinge_from_lineage`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_intent.py)
- [`tests/ops/check/test_intent.py::test_clearance_near_fails_by_near_policy`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_intent.py)
- [`tests/ops/check/test_intent.py::test_compiles_kinds_to_their_ops`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_intent.py)
- [`tests/ops/check/test_intent.py::test_fe_case_runs_once_for_loads_and_deflection`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_intent.py)
- [`tests/ops/check/test_intent.py::test_negative_control_clearance`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_intent.py)
- [`tests/ops/check/test_intent.py::test_kinds_keep_fixtures`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_intent.py)
- [`tests/ops/check/test_stop_intent.py::test_a_lid_that_rests_on_its_base_stops_at_the_wall`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_stop_intent.py)
- [`tests/ops/check/test_stop_intent.py::test_what_blocks_the_lid_before_the_stop_fails_it`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_stop_intent.py)
- [`tests/ops/check/test_stop_intent.py::test_parts_that_overlap_at_rest_are_stuck`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_stop_intent.py)
- [`tests/ops/check/test_stop_intent.py::test_a_thin_tab_in_the_way_of_a_large_door_is_found`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_stop_intent.py)
- [`tests/ops/check/test_stop_intent.py::test_a_long_reason_is_cut_between_words_and_kept_whole`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_stop_intent.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.intent --format json`
