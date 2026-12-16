---
package: WP-agent
tier: P0
---

# Agent interfaces: MCP server, warm modes, ASCII views, meta and workspace ops

Seven MCP tools reach every op; `serve jsonl` and the daemon keep a process warm; `view.ascii` pictures a model in
about 250 tokens; `meta.*` and `ws.*` report the environment and the workspace.

## MCP server

```text
cadforai serve mcp [--transport stdio|streamable-http] [--port N] [--expose OPS] [--allow-scripts]
                   [--allow-plugins] [--ws DIR]
cad_find(query="", namespace="", include_planned=False, limit=15)   empty query: namespace map
cad_describe(op, schema=False, examples=False, format="text")
cad_call(op, params=None, detail="normal", fields=None, since=None, wait_s=30)   "op1,op2": multi-call
cad_run(pipeline=None, steps=None, vars=None, only=None, wait_s=30)
cad_job(job="", action="status|wait|result|cancel|list", timeout_s=30)
cad_show(ref, path="", page=0)      r:ID, j:ID, a model or "ws"
cad_session(workspace=None, defaults=None, expose=None)
```

- Answers are text (the compact envelope); `view.render inline=true` adds PNG images.
- `cad_describe` defaults to one example. With `format="json"` parse the entire text as one
  object. Read availability, requirements, expected metrics and first-response workspace metadata.
  Add `schema=true` for input validation and `examples=true` for every example. See the
  [agent workflow](../agent-guide.md#let-an-agent-discover-and-verify-a-workflow) for replay.
- After `wait_s` a running call answers `{"job": "j:..."}`; `cad_job(id, "wait")` returns its envelope.
  `ctx.progress` becomes progress notifications; a client cancellation reaches `ctx.check_cancel`.
- `expose=["measure.mass"]` adds the tool `measure_mass` (the op's schema) and sends `tools/list_changed`.
- Resources `cadforai://docs/{topic}`, `ops/{name}`, `errors/{code}`, `ws/out/{+path}` (a produced file, by name
  or envelope path), `ws/results/{id}` (unrounded); prompts `design_loop`, `independent_review`, `new_plugin`.
- Inline inputs: `model.script(source=...)`, `io.read(content=..., format=..., encoding="text"|"base64")`.
- Workspace: `--ws`, `CADFORAI_WORKSPACE` or discovery (home or system folders: the per-user default), stated in
  the first response (`meta.workspace`) and by `cad_session`.
- Safety: stdout is protected; file refs stay in the workspace and `allow_roots`. streamable-http binds 127.0.0.1,
  keeps `cad_session` there, and without `--allow-scripts` / `--allow-plugins` refuses `model.script` and pipelines
  with `plugins:` (`E_SCRIPTS_DISABLED`) and skips workspace plugins: the process runs with
  `CADFORAI_ALLOW_SCRIPTS=0` and `CADFORAI_ALLOW_PLUGINS=0`, so nested calls and pool workers follow. Pipelines in a
  call never add plugin files.

```text
{"mcpServers":{"cad-for-ai":{"command":"cadforai","args":["serve","mcp"],"env":{"CADFORAI_WORKSPACE":"/path/to/project"}}}}
```

## Warm modes

```text
cadforai serve jsonl      in:  {"id": 1, "cmd": "call", "op": "meta.units", "params": {"value": "2 in"}}
                          out: {"id": 1, "out": <envelope or text>}     cmd: call find describe show run job session
cadforai daemon start|stop|status [--idle-s S] [--ws DIR]
```

The daemon's random authkey lives in `<state dir>/daemons/<hash16>.json` (owner-only, not in the workspace). It
serves `cadforai <op>` calls of its workspace warm (`CADFORAI_DAEMON=off` disables that); clients of another version
ignore it, and so do clients with `CADFORAI_ALLOW_PLUGINS=0` (it loaded the workspace's plugin files); it exits after
30 idle minutes or on `daemon stop`.

## Views

```text
view.ascii(model, view=top|bottom|front|back|left|right, width=48, mark=None, section_mm=None, pose={})
  -> text col_mm row_mm depth_range_mm marks(letter at_mm code ref)
view.render(model, views=["iso"], size_px=800, highlight=None, inline=False) -> views    files.<view> PNG
view.heatmap(model, metric, view=top, width=48) -> text value_min value_max              planned
```

`view.ascii` rasterizes on "nice" pitches (1, 2, 2.5, 5 x 10^k mm; rows at least twice as tall as columns, square
for flat pictures): a cell is drawn when half its 4 x 4 samples are covered, thinner parts one cell wide, `.` (far)
to `@` (near). Sketches and flats draw outlines (`#`, bends `:`); `pose` poses assemblies, `section_mm` cuts,
`mark=r:ID` letters its first five findings A..E. At most 64 x 32 characters. `view.render` needs pyvista.

```text
cadforai view.ascii model=fixture:box view=top width=40
```

## Meta and workspace ops

```text
meta.doctor() -> python platform version kernels extras tools cpus workers workspace plugins cache_mb
meta.units(value, to=None) -> value value_text unit canonical_value canonical_unit dimension
meta.validation(op, live_tools=false) -> stability validated_by rows(test expected actual tol status) failed evaluated skipped
ws.info() -> root default models versions results cache_mb jobs_running
ws.models(name=None, kind=None) -> rows(name v kind hash op time) names versions
ws.gc(keep_versions=5, max_cache_gb=None) -> freed_mb objects_removed versions_removed cache_entries_evicted
```

`meta.units value="300 K" to=F` gives 80.33 F; `value_text` has 7 digits (`value` shows 4); `value=torque` (or a
unit, or `?`) lists spellings. `meta.validation` re-runs an op's examples (no verdict when none ran). `ws.gc` evicts
the cache to `max_cache_gb` (else `settings.cache_gb`), then removes objects no kept version uses (it keeps the
newest `keep_versions` per name and anything used in the last minute); `freed_mb` counts both.

## Search

`data/synonyms.json` maps task words in US and UK spelling (gap -> clearance, centre of gravity -> mass);
`tests/search/phrases.json` keeps top-3 recall >= 90 %.

## Limits

- Calls run in server threads: heavy ops are not isolated, timeouts are cooperative, and pool work they start is
  not confined. Server jobs end with the server.
