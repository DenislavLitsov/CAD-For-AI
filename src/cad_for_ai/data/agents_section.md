## CAD_For_AI

Use this project's local CAD tools for geometry, measurements and manufacturing checks. When available,
use MCP `cad_find` → `cad_describe` → `cad_call`, or run the CLI in the project workspace.

```sh
cadforai ws info
cadforai ops
cadforai ops "wall thickness" --limit 3
cadforai describe measure.mass --schema
cadforai measure.summary model=fixture:cube
cadforai measure.mass model=fixture:cube material=material:pla --fields mass_g
cadforai check.fdm model=fixture:cube --detail summary
cadforai asm.bom asm=fixture:asm_hinge
cadforai report.card model=fixture:cube --detail summary
cadforai docs agent-guide
```

Replace the demonstration fixture with `models.out` from the producing operation. Use `name@v2` to
pin a revision and `model::feature.face` to select an entity. Lengths use mm and angles use degrees.
Read `ok`, then `verdict`, `warn` and `accuracy`. An incomplete report can exit 1 even when `ok` is true.
For the sample cube the card can lack slicing and design intents. Check `error.fix` before retrying.
Use `cadforai show` with the returned result ID for unrounded values. Read `cadforai docs` for topics.

For a selected feature or review pin, use `viewer.selection` or `viewer.notes`. Confirm the
workspace, revision, pose, age and verification status before acting. Recheck the geometry before
replying. Use `cadforai docs viewer` and `cadforai docs connect` for setup and client behavior.
