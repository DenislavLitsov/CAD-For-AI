---
package: WP-core
ops: none
tier: P0
---
# Core: contracts, kernels and runtime

The core owns no ops: it runs every other op the same way from Python, the CLI, pipelines and MCP, and returns one
compact JSON envelope per call.

## Calling ops

```
cadforai ops wall thickness                    # ranked signature lines (no words: the namespace map)
cadforai describe measure.thickness            # params with unit, default, range; metrics; errors; example
cadforai measure.thickness model=part.stl limit_mm=0.8
cadforai call measure.volume,measure.bbox model=part.stl      # multi-call: JSON array, OP.k=v for one op
$p = @'
{"model": "part.stl", "limit_mm": "0.8 mm"}
'@; $p | cadforai measure.thickness --json -   # PowerShell: params as JSON on stdin
```

- `k=v` is JSON when it parses (`12`, `[1,2]`, `true`), else a string (`"0.25 in"`, refs, selectors). The example
  lines of `describe` single-quote a whole `k=v` when needed, so they paste into bash, zsh and PowerShell 7; Windows
  PowerShell 5.1 drops double quotes inside arguments, so pass values holding JSON strings there with `--json -`.
- Python: `cad.call(op, **params)` never raises; `env.unwrap()` gives the full-precision Result.
- Flags: `--detail summary|normal|full --fields a,b --since r:ID --budget N --format text --no-cache --timeout S
  --parallel --job --ws DIR --plugin PATH`.
- Exit codes: 0 pass/warn/none, 1 fail or incomplete, 2 usage, 3 model/ref, 4 missing dependency/tool/plugin,
  5 tool failed, 6 timeout/cancel/size, 7 planned op, 10 internal.
- stdout holds exactly one line; prints from ops, OCCT and plugins go to stderr.

## Envelope

`ok op id summary verdict data checks findings models files method accuracy warn meta`, keys with units in their
suffix (`min_mm`, `mass_g`). `normal` stays within `settings.budget_tokens` (600), `summary` about 60; `since=r:ID`
returns only `changed`. Trust-critical warnings (units assumed, slivers removed, intent lost, low resolution, ...)
survive every detail level. Errors carry `code msg fix param retry did_you_mean allowed`: apply `retry`.

## Kernels

`mesh` (manifold3d, float64, labels in `face_id`), `surface`, `pointcloud`, `brep` (build123d/OCP, Python 3.11-3.14;
else `E_DEP_MISSING`), `sketch`, `flat`, `asm`, `toolpath`. B-rep to mesh tessellates at `tess_tol_mm`
(`W_AUTO_TESSELLATED`); mesh to B-rep is never implicit. Names (`hole.wall[0]`), tags and intents travel through
every op (`kernel.carry`).

Conventions both kernels share:
- Edges: `type=circle` is any circular edge, closed or not; `type=arc` a circular edge that is not closed (sketch and
  flat entities keep their own entity type). `edge_names()` maps each edge name to its polyline on meshes and
  B-reps (`BrepModel.edge_name_list()` gives the names by edge id). Mesh edges carry no convexity, so
  `edges(convex)` and `edges(concave)` match nothing on meshes (`E_REF_NOT_FOUND`).
- Unnamed faces, edges, vertices and bodies are reported as raw refs `<kind>:<id>@<hash8>`: pasteable as selectors
  for that version only (`W_REF_UNSTABLE`; another version gives `E_REF_STALE`).
- Mesh faces are label groups typed by fits: plane, cyl, cone, sphere when the fit is within 2 x `tess_tol_mm` and
  every facet normal is within 20 deg of the fitted surface (12-gon and finer walls are `cyl`, an 8-gon wall
  `other`).
- Planar sections cut the closed solid: a face lying in the plane is part of the section (`xy`, `plane:z=5`,
  `plane(<planar face>)`), whichever side its material is on. So at a step the outlines of both sides are united, and
  bodies that touch or overlap count once; walls up to 0.0001 mm apart touch. In a coarse B-rep, such as one from a file
  with few decimals, a face up to 0.005 mm beside the plane lies in it. B-rep sections keep true arcs. Mesh sections are
  exact for the polyhedron. The corners of a mesh from a file are rounded, and its faces lie in the plane within that
  rounding: that of float32 numbers, or 0.01 mm for `plane(<face>)` when the file has fewer digits. `accuracy.abs_mm2`
  states what that may change, up to a few percent beside rounds in a file with three decimals.
  A section that the B-rep kernel cannot complete is `E_GEOM_OP_FAILED`: section the mesh then (`model.convert to=mesh`).
  In a damaged part, for which `check.solid` fails, a section may be wrong without an error.
- `PlaneSpec` values (`xy`, `plane:z=5`, `bracket::plane(plate.end)`) are selectors, never model names.
- On an op that works on `bracket`, `bracket::plate.end` is `plate.end`; without a version it means the version of the
  call. A face, edge, vertex or body of another part or version is `E_PARAM_CONFLICT`, its number would be another face
  here. A plane, axis or point of another part is a place and allowed. Tags and intents store the selector alone.
- `model.convert to=brep method=primitives` builds exact planes only; curved regions answer `E_NOT_IMPLEMENTED`
  with the retry `method=faceted`.
- A name that several faces hold (two operands with a `primitive1.top`, or a face cut in two) becomes pieces `~1`,
  `~2`, numbered by their centres (x, then y, then z), in every boolean; the bare name selects all of them. An
  operation that leaves these faces alone, and every move, turn or mirror, keeps the numbers.
- Tags and intent targets stay on the entities they were put on, whatever these are called later
  (`kernel.trace` notes which face became which; see [references](../concepts/model-references.md)). Kernel steps and
  `ctx.call` take the notes. A nested call whose input has tags or intents, or was made from a model with some, therefore
  runs again instead of using its stored answer (not for a tool path, or a drawing of a solid). A model that an op builds
  from arrays has no notes: its faces are found by their names, a numbered one (`wall~2`) only while the name has the same
  pieces. A model that an op reads from the workspace keeps the tags and intents it has there. A kernel step on such a
  model drops them, with `W_TAG_LOST`: use `ctx.call` there.
- Sketch entities keep ids `e<k>` for selection and may carry a `key` (sketch.rect: `n e s w`), the edge id that
  extruded sides are named by (`plate.side[n]`). Where three or more entities meet, profiles are the faces of the
  drawing, whatever the entity order.
- `kernel.sketch.moved_entity` moves, turns, mirrors and scales the entities of sketches and drawings. `ENTITY_FIELDS`
  says for each field whether it is a place, a length or an angle. A field that is not listed there stays as it is.
- A B-rep solid whose faces point inwards is not a valid solid: `BrepModel.check()` reports it and
  `BrepModel.outward()` turns it outward (`W_BREP_REORIENTED`).
- Triangles from outside become a mesh through `SurfaceModel.to_mesh()`. Their corners are joined by position, and bodies
  that share some stay bodies of their own (`kernel.weld`). It puts bodies right that are inside out, there twice or
  overlap (`kernel.bodies`, `W_BODIES_FAULTY`). `MeshModel.from_arrays()` is for triangles that an op made: it
  refuses a mesh whose total volume is negative and looks at nothing else.

## Runner

- Workers: `python -m cad_for_ai.runner.worker` processes, one per 2-CPU slot of the process affinity (6 CPUs: 3
  workers), capped by `CADFORAI_MAX_WORKERS`; thread variables (`OMP_NUM_THREADS` ...) set at creation, stdout to
  stderr. Scripts need no `if __name__ == "__main__"` guard.
- CPU slots: OS file locks in the per-user cache; concurrent cadforai processes never use more CPUs than the
  affinity. Heavy ops hold a slot; `threads="all"` ops wait for idle workers and hold every slot; orchestrators
  (`runs_in="main"`) hold none, so the work they submit can lease one.
- Timeouts (`timeout_s`, else 10/60/600/3600 s by cost) kill the worker's process tree and answer `E_TIMEOUT`;
  `Pool.cancel` stops an op at its next `ctx.progress`.
- Jobs: `--job` prints `{"job": "j:..."}` (Python `cad.call(..., job=True)`: an envelope whose `id` and `meta.job`
  are the job id); the runner survives the caller where job-object breakaway is allowed, else `detached: false` with
  `W_JOB_NOT_DETACHED`. Files: `.cadforai/jobs/j-<hex>/`.

## External programs

One `ToolAdapter` per program (`tool:<name>`): lookup (config `tools.<name>.exe`, PATH, install dirs), version
probe, isolated workdir, argument lists only, inherited CPU slot, process-tree kill on timeout, exit codes from a
data file, success judged from output files, `repeat=2` hashes outputs (`W_NONDETERMINISTIC`; an adapter can leave a
log out of the comparison). Missing programs give `E_TOOL_MISSING` with the config fix; `tools.<name>.args` places
arguments before the program's own (a wrapper or a stand-in script).

## Plugins

Installed distributions (entry point `cad_for_ai.plugins`), workspace `cadforai_plugins/*.py` (not `test_*.py`),
`CADFORAI_PLUGIN_PATH` and `--plugin`. Free-form ops are `x.<plugin>.<op>`. A broken plugin is listed by
`cadforai doctor` with `E_PLUGIN` and a log; calling its ops gives that error. `CADFORAI_ALLOW_PLUGINS=0` (as servers
set it) loads no plugin file at all in that process; installed distributions still load.

## Workspace and cache

`--ws DIR` > `CADFORAI_WORKSPACE` > the nearest `.cadforai/` or `cadforai.json` at or above the start folder (the cwd
or `CADFORAI_START_DIR`) > the start folder itself, which the first call makes a project (never a home, system or
application dir) > the project open in the [viewer](viewer-follow.md#choose-a-workspace), or the one it showed last >
a per-user default. When nobody named the folder, the first reply of a process says which one it was in
`meta.workspace` (`workspace` in the plain answers of commands such as `cadforai show`), with `W_FOLDER_ASSUMED` or
`W_VIEWER_CLOSED` for the viewer's project or a new one. The per-user default also replaces a named home, system or
application dir, with the same warning.

Models are versioned (`bracket@v3`); identical calls return the same id with `meta.cached` (the key covers
`unitless_files`, an input file by its path and content, and a model by its name and content); a cached call names its
models again, as a fresh run would; `cadforai ws gc` also evicts the cache down to `settings.cache_gb`. It deletes old
versions for good, so it (and `ws.gc`) runs only in a folder that somebody named: with `--ws`, `workspace=`, a session
or `CADFORAI_WORKSPACE`. In any other it refuses with `E_WS_NOT_NAMED`.
- A stored answer is used again only while everything else it was made from is unchanged too: models, prints and files
  an op looks up by name, profiles and tables, settings (currency, default material and printer), and what inner calls
  read. After a change, or when an inner call failed for a temporary reason (a locked file), the call runs again under a
  new id; the earlier id keeps the earlier answer. Ops of your own script or notebook run at every call; a different
  answer gets a new id.
- An op that returns no model (a check, a measurement, a report) leaves names and versions alone. Models that its inner
  calls save become objects without a version (`bracket@<hash8>`), and only that inner call finds them under their name.
  Recipes (`design.*`, `opt.parameters`, composite ops) save what their steps save, unless a check runs them. An op of a
  plugin or of your own script keeps what it saves with `save_as`. A copy that it makes of a part without that is found
  by its own next calls only.
- The ops that run calls somebody has given them (`check.regress`, `check.intent`, `check.rules`, `report.regress`) change
  no file either. A file named in such a call is written to `.cadforai/out/check-*/`, for each case, requirement or rule
  to a folder of its own. The steps after it find it under that name, and assertions see that name. The answer of the
  call itself tells a script, an op of a plugin or the next step where the file is. `ws.gc` clears these files away, and
  so does a later check once they have not been used for a day.
- Inside such a check, a design script or an op of a plugin is stopped with `E_FILE_APART` when it goes to such a file by
  its name in the project: when it asks for the file, opens, moves or deletes it, or lists its folder while the project
  has no file of that name. It is stopped as well before it deletes or moves away a model, drawing, machine program or
  sidecar that the project had when the case began. What was asked is not judged then (status `error`), also when the
  code catches the error. An OpenSCAD source that names such a file is refused, and so is a step that writes
  `cadforai.json` or a plugin, which the toolkit reads from the project alone.
- At the path that the answer tells, such code finds what the folder in the project would hold in the user's own run. A
  file that it puts beside the export is found under its name afterwards. One that it asks for there is a copy of the
  project's. A list of that folder is refused while the project has more files in it.
- Default names: an op that changes a model saves the next version of its main input (`bracket@v4`), whatever the
  parameter is called (`model`, `a`, `wall`, `asm`, `sketch`, `target`), so two calls on the plain name keep both
  changes. An op that makes something else of it saves `<input>-<op>`, and the input's name keeps meaning the input:
  another kind of model (a flat, a sketch, a toolpath, a display surface: `l_sheet-unfold`, `peg-materials`), a
  variant, a pose or a sheet of it (`beam-topology`, `house-scale_for_print`, `rig-pose`, `plate-views-sheet`), or what
  it has in common with another part (`op=intersect` of the booleans: `case-boolean`).
- When a call names an older version itself (`bracket@v2`), its result is the newest one all the same. `W_VERSION_RACE`
  says up to which version changes are missing in it, also when the answer comes from the store. To see what a change
  has removed, `part.boolean a=bracket@v2 b=bracket op=cut save_as=removed` leaves the name alone. For the steps of a
  recipe see [pipelines](pipelines-and-intent.md#pipelines).
- An exact solid that comes back as triangles (`print.place`, `mesh.hollow`, `mesh.boolean`) is an edit as well: the name
  then stands for the mesh. `W_AUTO_TESSELLATED` says which version is the exact part (`the exact part is bracket@v2`),
  and so does the error of an op that needs an exact solid. Use that version for STEP files and further features.
- `meta.read` lists the versions that the plain names of a call stood for (`block` was `block@v2`).

## Accuracy and limits

- The runtime adds no numeric error: values, `accuracy` and `method` come from the ops.
- Windows affinity masks cover one processor group (64 CPUs); macOS cannot pin processes, so slots only count CPUs.
- File plugins are loaded per process (CLI, workers, jobs), never into the warm manifest.
