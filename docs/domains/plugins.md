---
package: WP-plugins
tier: P0
---

# Plugin kit: contract tests, scaffolds, plugin index, reserved contracts, generic suites

Everything that checks an op the same way, built-in or plugin: the contract kit, the scaffolds that pass it
unchanged, the plugin index, the reserved contracts and the generic suites run over the whole tree.

## Commands

```
cadforai plugin new NAME --kind calc|measure|check|build|format|tool|rules|composite [--implements OP] [--package]
cadforai plugin test TARGET [--areas spec,run] [--no-tests] [--max-examples N] [--timing]
cadforai plugin ls | pack DIR [--out DIR] | index [WORDS] [--refresh [--from URL|FILE]]
cadforai ops --planned
```

`test` takes a plugin file or directory, a distribution, an op name or a rule pack; it needs the `plugin-dev` extra
(pytest, hypothesis, jsonschema), prints one JSON line and exits 0 (pass) or 1. `new` refuses to overwrite files
(E_SCAFFOLD_EXISTS, exit 2) unless `--force`. See [writing plugins](../plugins/writing-plugins.md).

## Contract kit areas

| Area | Checks |
|---|---|
| spec | name and namespace, semver, summary <= 90, params documented and unit-suffixed, no reserved names, `returns`, >= 1 example, registered codes (also literal ones; a plugin's own as E_X_<P>_/X_<P>_), `validated_by` ids exist, interface cases |
| import | no module-level scipy, shapely, skimage, trimesh, networkx, OCP, build123d, pyvista, vtk, mcp, yaml, ezdxf, psutil, also via helper modules (meta-path blocker in a fresh interpreter); no output; `--timing`: < 0.3 s over `import cad_for_ai` |
| schema | valid JSON Schema 2020-12, examples validate, describe builds (<= 350 tokens: warn), signature line < 160 chars (> 40 tokens: warn) |
| run | each example twice in-process: cost-class time, nothing on fd 1, writes only in the workspace or temp, threads <= `len(ctx.cpus)` + 1, declared metrics, JSON-safe, no NaN, normal envelope <= 600 tokens, summary <= 160 ASCII, `expect`, identical normalized envelopes |
| errors | fixed bad values and hypothesis draws (wrong types, 0, negative, NaN, empty or clockwise outlines, open meshes, unknown refs, wrong units): a registered CadError with a fix, never a raw exception or a result without a value |
| geometry | produced models non-empty, valid, declared body count, no slivers, every face named |
| calls / layering | (this repository) literal `ctx.call` targets are the package's own ops or calls it declares; `lib/<area>` imports core, kernel, types and its own area |
| accept | providers (`implements=`) pass the interface's cases |

Python: `cad_for_ai.testing.contract` (`assert_contract`, `assert_plugin`, `assert_spec`, `assert_run`,
`assert_errors`, `plugin_sandbox`, `assert_case`, `load_cases`, `appendix_a_ids`) and `cad_for_ai.plugins.contract`
(`run_kit`, `check_*` returning `Problem(area, check, target, msg, sev)`). Warn-level problems never fail.

## Generic suites (run after the merge)

- `tests/contract/`: the kit on every registered op (`test_contract.py`), imports of op, CLI, mcp, serve and
  pipeline modules, layering, calls, fd-1 silence, carry (integration) and golden files. Ops are collected from a
  fresh manifest, so ops that land later are picked up; ops needing a missing extra or tool skip.
- Golden files `tests/golden/<op>.json`: the normal envelopes of an op's examples without `meta`, ids and volatile
  metrics; compared in the golden lane (or `CADFORAI_GOLDEN=1`), written only with `--update-golden` (or
  `CADFORAI_UPDATE_GOLDEN=1`); a changed file needs a CHANGELOG line "results changed" naming the op.
- `tests/regression/test_cases.py`: every case of `tests/regression/cases/R-<pkg>-<nnnn>.json` inside
  `testing.case_context(case)`; near_policy fail by default; unknown ops skip. `test_appendix_a.py`: every case id
  of appendix A exists.

## Plugin index

`ecosystem/plugins.json` (schema `plugin-index-1`: name, pypi, namespace, ops, implements, kit, core) ships as
`data/plugin_index.json`; `plugin index --refresh` stores a newer copy per user (never automatic);
`CADFORAI_PLUGIN_INDEX` names another file (`plugin index` reads env, refreshed, snapshot). The fix of
E_NOT_IMPLEMENTED names the providers of the shipped snapshot with their install command, shown, never run (the
refreshed copy and the variable once core issue impl-plugins/CI-1 is fixed).

## Reserved contracts

28 `@interface` contracts with one analytic case each, in the namespaces `cam` (face, pocket, contour, drill, post,
read), `nest` (rect, true_shape), `arch` (wall, slab, opening, stair, scale_for_print), `asset` (uv_unwrap, lod,
texture_bake, materials), `scan.register`, `frame.member`, `route.pipe`, `mold.split`, `flatten.surface`, `opt`
(topology, parameters), `cost` (fdm, cnc, sheet) and `ecad.board_outline`. Calling one gives E_NOT_IMPLEMENTED
(exit 7). Case fixtures: `drill_plate`, `cnc_square`, `right_wedge`, `icosphere`, `uv_cube`, `box_cloud`.

## Limits

The kit samples behaviour: hypothesis draws (20 per op, 10 in the generic suite), two runs for determinism, a thread
peak sampled every 2 ms, Python-level file writes (audit hooks; writes from C code are not seen). Dimensional
parameters without a unit type are found by name and description words.
