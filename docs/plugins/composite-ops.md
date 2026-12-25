# Composite ops

A pipeline file with an `op:` header registers as an op, so a proven workflow becomes one call with its own
signature and metrics. The pipeline package's op loader reads `*.cadforai.json|yaml` files from plugin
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
- Each metric in `returns` needs a `from` reference starting with `$`. For a `foreach` step, `$vol.data.volume_mm3`
  collects all values in order and `$vol[0].data.volume_mm3` selects the first.
- Check the verdict even when `ok` is true. A step error or failed assertion sets `verdict` to `fail`. It is `pass`
  when every assertion and every step with a verdict of its own holds: `design.checks_passed` counts them. An op that
  checks nothing has no verdict.
  A reference to a missing metric or a step with no result gives `null` and a `W_OUTPUT_UNRESOLVED` warning
  naming the return. Other resolved metrics stay available in `data`. A stored case, a requirement or a rule on the op
  notices such a step and says what was wrong with it.
- Independent steps can run in parallel. Each step uses its own cache policy.
- Every problem of the file is reported at once in E_PIPELINE_INVALID.

Scaffold: `cadforai plugin new x.<plugin>.<op> --kind composite`; `cadforai plugin test <file>` runs the kit on it
like on a Python op.
