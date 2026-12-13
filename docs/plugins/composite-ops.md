# Composite ops

A pipeline file with an `op:` header registers as an op, so a proven workflow becomes one call with its own
signature, metrics and cache entry. The pipeline package's op loader reads `*.cadforai.json|yaml` files from plugin
directories (the workspace `cadforai_plugins/`, a distribution's data directories).

```json
{"cadforai": 1,
 "op": {"name": "x.parts.size_report", "version": "0.1.0", "summary": "Volume and size of a part in one call"},
 "inputs": {"model": {"type": "ref", "kinds": ["mesh", "brep"], "doc": "the part"}},
 "steps": {"vol": {"op": "measure.volume", "with": {"model": "$inputs.model"}},
           "box": {"op": "measure.bbox", "with": {"model": "$inputs.model"}}},
 "returns": {"volume_mm3": {"from": "$vol.data.volume_mm3", "unit": "mm3"},
             "size_mm": {"from": "$box.data.size_mm", "unit": "mm"}}}
```

- `op.name` is `x.<plugin>.<op>` (the file name does not matter), `version` semver, `summary` <= 90 characters.
- `inputs`: parameter -> `{"type": "ref"|"float"|"int"|"str"|"bool"|"list"|"dict", "kinds", "unit", "default",
  "doc"}`; names follow the unit-suffix rule (`limit_mm` with `"unit": "mm"`).
- `steps` are ordinary pipeline steps (`op with assert needs foreach`); `$inputs.<name>` reads a parameter and
  `$<step>.data.<metric>` a step's metric.
- `returns`: metric -> `{"from", "unit", "doc"}`; failed steps or assertions set the verdict.
- Steps run in parallel where the graph allows and are cached one by one.
- Every problem of the file is reported at once in E_PIPELINE_INVALID.

Scaffold: `cadforai plugin new x.<plugin>.<op> --kind composite`; `cadforai plugin test <file>` runs the kit on it
like on a Python op.
