# model.tag

Store a tag that names the entities a selector matches; later versions re-resolve it.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | the model to tag. |
| `name` | `str` | required | the tag, [a-z][a-z0-9_]* (later used as a selector, e.g. faces(tag=mount) or mount). |
| `select` | `str` | required | a selector of section 4.9 relative to the model, e.g. "faces(type=cyl,r=2.2)". |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `matched` | count | scalar | entities the selector matches |
| `names` | ref | list | names of the matched entities (first 20) |

## Interpretation

The selector itself is stored and re-resolved on every new version (W_TAG_LOST when it resolves to
nothing). Selectors with a point, near= or a raw index store the faces' fingerprints instead. A tag name
already on the model is E_PARAM_CONFLICT: tags are carried through every op, never replaced.

[Diagnostics](../errors.md) include `E_REF_NOT_FOUND`, `E_REF_SYNTAX`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`.

## Example 1

tag the top face of a 10 mm cube

Pass this object to the MCP tool `cad_call`. For `cadforai model.tag --json -` send just `params` on stdin.

```json
{
  "op": "model.tag",
  "params": {
    "model": "fixture:cube",
    "name": "lid",
    "select": "faces(normal=+z)"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "matched": 1,
    "names": [
      "cube.top"
    ]
  },
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "model.tag@1.0.0",
  "summary": "tag lid: 1 face (cube.top)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `matched` | 1 | 0.0 |

## Verification

- [`tests/ops/model/test_tag.py::test_tag_top_face_of_box`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_tag.py)
- [`tests/ops/model/test_tag.py::test_tag_survives_translation`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_tag.py)
- [`tests/ops/model/test_tag.py::test_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_tag.py)
- [`tests/ops/model/test_tag.py::test_point_selector_stores_a_fingerprint`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_tag.py)

[Related operations](../capabilities.md#model) · [Agent guide](../agent-guide.md) · `cadforai describe model.tag --format json`
