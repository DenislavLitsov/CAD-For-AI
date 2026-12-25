# model.intent

Add a typed design intent (clearance, load, min_wall, ...) to a model.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | the model. |
| `kind` | `str` | required | an intent kind (docs page: targets, params). |
| `targets` | `list[str]` | required | selectors on the model (lid/<sel> on assemblies). |
| `params` | `dict` | `{}` | the kind's params, e.g. {"min_gap_mm": 0.35}. |
| `id` | `str \| None` | `null` | the intent id; default <kind>_<n>. |
| `why` | `str` | `""` | the reason, echoed by check.intent. |
| `near_policy` | `warn\|fail \| None` | `null` | warn or fail inside the accuracy band. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `intent_id` | str | scalar | id of the added intent |
| `intents` | count | scalar | intents on the model now |
| `nominal_mm` | mm | scalar | dimension intents without nominal_mm: the value measured now and stored |
| `converted` | str | list | unit strings of params converted: params.<key>: <text> -> <value> |

## Interpretation

Targets stay on the entities they select now, as tags do (model.tag), and directions in params (force_n,
pull, direction, plane) turn with the part. So do the selectors, directions and points in params.with of an
assert; write them without a model: the one that is checked is meant. A filter such as faces(type=cyl) also
takes in faces that are added later, for kinds that look at every face (min_wall, no_seam, ...) and for the
region or select of an assert; else W_INTENT_PARTIAL names them. A dimension without nominal_mm stores the
value measured now. Intents are never replaced.

[Diagnostics](../errors.md) include `E_PARAM_MISSING`, `E_PARAM_CONFLICT`, `E_PARAM_RANGE`, `E_REF_NOT_FOUND`, `E_EXPR_INVALID`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai model.intent --json -` send just `params` on stdin.

```json
{
  "op": "model.intent",
  "params": {
    "kind": "clearance",
    "model": "fixture:two_boxes",
    "params": {
      "min_gap_mm": 0.3
    },
    "targets": [
      "box_a.top",
      "box_b.top"
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "intent_id": "clearance_1",
    "intents": 1
  },
  "models": {
    "out": "two_boxes@v1"
  },
  "ok": true,
  "op": "model.intent@1.0.0",
  "summary": "intent clearance_1 (clearance on box_a.top, box_b.top); 1 intents"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `intents` | 1 | 0.0 |

## Example 2

measure the outside span and store a positive tolerance of 0.2 mm

Pass this object to the MCP tool `cad_call`. For `cadforai model.intent --json -` send just `params` on stdin.

```json
{
  "op": "model.intent",
  "params": {
    "kind": "dimension",
    "model": "fixture:two_boxes",
    "params": {
      "plus_mm": "0.02 cm"
    },
    "targets": [
      "box_a.side[-x]",
      "box_b.side[+x]"
    ]
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `nominal_mm` | 20.5 | 1e-06 |

## Verification

- [`tests/ops/model/test_intent.py::test_required_params`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_intent.py)
- [`tests/ops/model/test_intent.py::test_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_intent.py)
- [`tests/ops/model/test_intent.py::test_clearance_intent_on_two_boxes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_intent.py)
- [`tests/ops/model/test_intent.py::test_unit_strings_and_default_ids`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_intent.py)
- [`tests/ops/model/test_intent.py::test_intent_survives_a_later_op`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_intent.py)

[Related operations](../capabilities.md#model) · [Agent guide](../agent-guide.md) · `cadforai describe model.intent --format json`
