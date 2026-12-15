## CAD_For_AI

Use this project's local CAD tools for geometry, measurements and manufacturing checks. When available,
use MCP `cad_find` → `cad_describe` → `cad_call`, or run the CLI in the project workspace.
For machine-readable requirements and tested calls, request `cad_describe` with
`format="json"`, `schema=true` and `examples=true`. Replay setup steps only in a fresh workspace.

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

For 3D printing, use `io.write` to export STL or 3MF and `io.read` to verify the result. Check
local tools with `slice.detect`, inspect settings with `slice.config` and use `slice.run` with
OrcaSlicer or PrusaSlicer. Read the resulting `files.gcode` with `gcode.read` and check travel,
retractions and layer coverage with `gcode.stats` and `gcode.fill`. The MCP calls and expected
results are in `cadforai docs agent-guide`.

Use `viewer.focus` to point out a pinned face or a saved finding. The human chooses **Show** or **Dismiss**.
For a selected feature or review pin, use `viewer.selection` or `viewer.notes`. Confirm the
workspace, revision, pose, age and verification status before acting. Recheck the geometry before
replying. Use `cadforai docs viewer` and `cadforai docs connect` for setup and client behavior.
