# model.info

What a model is: kind, name, version, hash, provenance, lineage, tags, intents and names.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | any model ref (workspace name, name@vN, file, fixture or r:ID). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `kind` | enum | scalar | model kind |
| `name` | str | scalar | workspace name (fixtures: the fixture, files: the stem) |
| `version` | count | scalar | workspace version number (name@vN) |
| `hash` | str | scalar | first 8 hex digits of the version hash (name@<hash8> selects it) |
| `units_source` | str | scalar | where the units came from: native, assumed, step_header, ... |
| `provenance_op` | str | scalar | the op that made this version |
| `lineage` | str | list | sorted names of every op among its ancestors |
| `tags` | str | map | agent tags: tag -> stored selector |
| `intents` | table | table | design intents: id, kind, targets |
| `names` | str | list | entity names (faces; sketches and flats: entities) |
| `parts` | table | table | assemblies: part, source, material |

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai model.info --json -` send just `params` on stdin.

```json
{
  "op": "model.info",
  "params": {
    "model": "fixture:cube"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "hash": "004690d1",
    "kind": "mesh",
    "name": "cube",
    "names": [
      "cube.bottom",
      "cube.side[+x]",
      "cube.side[+y]",
      "cube.side[-x]",
      "cube.side[-y]",
      "cube.top"
    ],
    "units_source": "native"
  },
  "ok": true,
  "op": "model.info@1.0.0",
  "summary": "cube: mesh, hash 004690d1, 6 names"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `kind` | mesh | 0 |
| `units_source` | native | 0 |
| `names[0]` | cube.bottom | 0 |

## Example 2

read the pinned revision and verify both the new tag and its provenance

Start in a fresh temporary workspace. Run each setup call below with `cad_call` in order. Check `ok` and wait for any job to finish before continuing.

```json
{
  "op": "model.tag",
  "params": {
    "model": "fixture:review_pair",
    "name": "other",
    "save_as": "reviewed",
    "select": "box_b.top"
  }
}
```

Pass this object to the MCP tool `cad_call`. For `cadforai model.info --json -` send just `params` on stdin.

```json
{
  "op": "model.info",
  "params": {
    "model": "reviewed@v1"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `version` | 1 | 0 |
| `tags.other` | box_b.top | 0 |
| `provenance_op` | model.tag | 0 |

## Example 3

read the source and material of each assembly part

Pass this object to the MCP tool `cad_call`. For `cadforai model.info --json -` send just `params` on stdin.

```json
{
  "op": "model.info",
  "params": {
    "model": "fixture:asm_hinge"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `parts[1].material` | material:petg | 0 |

## Verification

- [`tests/ops/model/test_info.py::test_fixture_info`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_info.py)
- [`tests/ops/model/test_info.py::test_workspace_versions_tags_intents`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_info.py)
- [`tests/ops/model/test_info.py::test_names_with_equal_content`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_info.py)
- [`tests/ops/model/test_info.py::test_assembly_parts`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_info.py)

[Related operations](../capabilities.md#model) · [Agent guide](../agent-guide.md) · `cadforai describe model.info --format json`
