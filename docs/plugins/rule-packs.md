# Rule packs

A rule pack turns a shop's, print farm's or machine's limits into checks without code: `check.rules(model, pack)`
runs every check's op on the model and evaluates its assertion.

```json
{"rules": "cnc.shop_basic", "version": "1.0.0", "source": "the shop's tool list and machine limits",
 "checks": [
  {"id": "inner_radius", "op": "check.cnc", "with": {"tools": ["tool:endmill_3"]},
   "assert": "min_inner_radius_mm >= 1.5", "sev": "fail", "why": "smallest end mill is 3 mm"},
  {"id": "pocket_ratio", "op": "check.cnc", "assert": "max_depth_width_ratio <= 4", "sev": "warn"}]}
```

- `rules` is the pack name (`check.rules model=part pack=cnc.shop_basic`), `version` is semver, `source` says where
  the limits come from.
- `checks[].id` is unique `[a-z][a-z0-9_]*`; `op` is any registered op; `with` adds parameters besides the model.
- `assert` is one expression over the op's result: metric names with their units (`min_gap_mm >= 0.35`), limits with a
  unit (`time_h <= 90min`, converted into the [unit of the name](../domains/pipelines-and-intent.md#units-in-formulas-and-limits)),
  `within(x, target, tol)`, `checks["fdm.islands"].status`, `abs min max len`.
- `sev` is `fail` (the pack fails) or `warn`; `why` is echoed in the result.
- A limit that cannot be evaluated, such as `mass_g <= 5mm`, fails. Its value is then `E_EXPR_INVALID`, and the summary
  gives the reason.
- Result: a `rules` table (id status value limit) and `failed`.
- Files: `cadforai_profiles/rules/<name>.json` in the workspace, `rules/` in a plugin's data directories, or the
  package's `data/rules/`. Schema `rules-1`.

Scaffold: `cadforai plugin new <plugin> --kind rules` writes `cadforai_profiles/rules/<plugin>.json`;
`cadforai plugin test` on that file checks the shape, that every op exists, that every assertion compiles and reads
only metrics its op returns (`volum_mm3`: did you mean `volume_mm3`?), and that ids are unique; each problem names
`<file>#<check id>`.
