# Pin a revision and repeat a calculation

A workspace is the local directory where CAD_For_AI records model names, results, jobs,
artifacts and settings. Give the CLI, Python client, viewer and agent the same workspace
when they need to share a part. Use separate workspaces for unrelated projects.

## Confirm the project before writing

Run `cadforai ws info` in the intended folder. A command-line `--ws DIR` takes
precedence over `CADFORAI_WORKSPACE`. Otherwise discovery looks for a project marker,
`.cadforai` or `cadforai.json`, in the current directory and above it. Without one the
current directory becomes a project with the first call. In a home, system or application
folder (on Windows also the temporary folder) the project of the viewer is used, open or
last shown, and a per-user location when there is none. The
[full order](../domains/viewer-follow.md#choose-a-workspace) applies to the command line,
Python and servers alike.

When you did not name a folder, the first reply of a process shows it in `meta.workspace`.
`W_FOLDER_ASSUMED` warns that models go to the viewer's project or to a new one, and
`W_VIEWER_CLOSED` that they go to the project the viewer showed last. Name the folder
if you expected another one. In an MCP client, confirm the active workspace with `cad_session`.

In Python, `session(Path.cwd())` selects the current directory. For isolated tests,
pass a temporary directory as `workspace=` on every `call` that belongs to the test.
Keep paths relative to it. Do not mix project data with source code or shared fixtures.

## Make two versions of a blank

Run in an empty workspace. The first call creates `blank@v1`. Changing the height and
saving to the same name creates `blank@v2`.

```sh
cadforai mesh.primitive shape=box "size_mm=[10,20,30]" save_as=blank
cadforai mesh.primitive shape=box "size_mm=[10,20,32]" save_as=blank
cadforai model.history model=blank
cadforai model.diff a=blank@v1 b=blank@v2
```

The difference in bounding dimensions is `[0,0,2]` mm. The volume changes by
10 × 20 × 2 = 400 mm³ and the area by 120 mm². The box is centred, so both end
faces move by 1 mm. Reversing the inputs reverses the signed differences.

`blank` alone resolves to the current version. Use the exact reference from
`models.out` in a measurement request and keep it in the report. A history record also
points to the result that saved the model. Saving identical content to the current
name can reuse a version number. Count history rows when you need revisions.

## Interpret repeated calls

A cache hit can return the same result ID and `meta.cached`. The runtime can save
a returned model under a name again on a cache hit. A previous run's ID alone
therefore says little about what a bare name means now.

For reproducible comparisons, keep the input reference, operation version, units,
profile, tool version and settings. A geometry edit, a changed source file or a
different option may invalidate the comparison. Use `--no-cache` to request a fresh
calculation when checking repeated measurements or external tool behaviour.

To repeat a computation outside the workspace, keep the source geometry, scripts,
settings and any exported metadata together. A local `r:` identifier has meaning
in the workspace where its stored response exists. To share geometry, export it
with [io.write](../ops/io.write.md) and [verify it after import](../quickstart.md).

For live updates, use the [workspace event stream](../domains/workspace-events.md).
Always read the saved revision before acting on an event. A later change may have
arrived while an agent was examining the first one.
