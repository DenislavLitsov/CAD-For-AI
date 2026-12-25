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

## Know what a result is called

Without `save_as`, an operation that changes a part saves the next version under the same name. It does not matter how
the parameter is called: `part.hole model=plate`, `part.boolean a=plate`, `arch.opening wall=house` and
`asm.mate asm=rig` all go on from the plain name, and a second call keeps the first change. An operation that makes
something else leaves the name alone and adds its own: `plate-views` is a drawing of `plate`, `beam-topology` a lighter
beam, `peg-materials` a coloured surface for a picture. A second setting therefore starts from the same part again.
An intersection is saved in this way too (`case-boolean`), because it is often made only to see how far two parts
overlap. `model.history` lists the earlier versions. The page of an operation says under `save_as` what its result is
called.

A reply shows in `meta.read` which version a plain name stood for. When several people or steps work on one part, pass
the exact reference from `models.out` on. A change to an older version that you name yourself (`plate@v1`) becomes the
newest one, and the reply warns that what changed in between is not in it.

An exact part can come back as triangles, for example from `print.place` or `mesh.hollow`. The name then stands for the
mesh. The warning says which version is the exact part, such as `plate@v2`. Use this one for a STEP file or a fillet.

## Check a part without changing it

Operations that check, measure or report leave the names and versions of a project as they
are, whatever they call inside. `check.intent` turns a copy of a part that has to lie on one
of its faces, and [check.regress](../ops/check.regress.md) may round an edge or run a whole
recipe. What such an inner call saves is kept without a version. The steps after it find it
under its name, the project does not. A reference with a hash, such as `blank@3f9a12bc`,
loads it until `ws.gc` clears it away.

Your files stay as well. A stored case that exports a part, draws it or posts a machine
program writes to `.cadforai/out/` in place of the file it names. The steps after it read the
new file under that name, and an assertion on `path` or `files` sees the name too.
[ws.gc](../ops/ws.gc.md) clears away the files that checks have written.

A design script and an operation of a plugin open files by themselves. They find the new file
at the path that the export returns in `files.out`, and a recipe hands it on as
`$export.files.out`. That works in every run. One that goes to the file by its name in the
project would find your file there, or none. Inside a check it stops with `E_FILE_APART`, and
the check says that it could not judge the case. The same happens when it deletes or moves
away an export that was there before, and when an OpenSCAD source names a file which the
check has written.

Operations that return a model save it as described above, and so do the steps of a recipe
that you run yourself.

## Interpret repeated calls

A cache hit returns the stored answer with the same result ID and `meta.cached`. The
runtime can save a returned model under a name again on a cache hit. A previous run's ID
alone therefore says little about what a bare name means now. When a repeated change of an
older version (`part.hole model=plate@v1`) takes the name back, its reply says up to which
version changes are missing in it (`W_VERSION_RACE`), just as a fresh calculation would. A call
that makes the part anew, or that chooses the name with `save_as`, starts the name again without
a warning.

A stored answer is used again only while everything it was made from is unchanged. That is
more than the parameters of the call. It includes a zone, a print or another part that a
requirement knows by name, a file named in a text, profiles and tables, the default material
and printer, the currency, and whatever an inner check read. After a change the same call
calculates again and gets a new result ID. The earlier ID keeps the earlier answer, so
[report.diff](../ops/report.diff.md) can compare the two. When an inner check failed for a
temporary reason, such as a locked file or a full disk, the same call checks again. An
operation defined in your own script or notebook runs at every call; a different answer
gets a new result ID there too.

An edit belongs to the model named in the call. Two models with equal content each get their
own new version, even when the same operation is applied to both.

A design script is followed through every file it opens, asks about or lists, in any folder,
every module it imports and every model it loads. Installed packages count by their version:
after one was installed, upgraded or removed, scripts run again. Files that a script writes
are written again when they are gone. Models that it saves itself, with `cad.save` or an
inner `save_as`, are not saved again by a stored answer, so return the parts you want to keep.
A script that searches the whole project folder also meets the records of the toolkit in
`.cadforai`. They grow with every call and do not count; the files in `.cadforai/out` do.

The answer of a script is stored when another run would find what this one found. A script
that looks for a file and then creates it therefore runs a second time before its answer is
stored. These scripts run every time:

- a script that changes what it looked at, for example a counter in a file, a log it adds to
  or outputs that it numbers after the files already there
- a script that starts another program, opens a network connection or uses a library that
  reads files out of sight, such as `h5py` or `ifcopenshell`
- a script that calls an operation whose answer is never stored, such as `io.write` or
  `model.info`, or an operation in another workspace

The clock, file times, random numbers, environment variables and files of the operating
system are not followed, nor what a script learns from an error that it catches while it
moves, creates or deletes a file. Use `--no-cache` to request a fresh calculation there and
when checking repeated measurements or external tool behaviour.

For reproducible comparisons, keep the input reference, operation version, units,
profile, tool version and settings.

To repeat a computation outside the workspace, keep the source geometry, scripts,
settings and any exported metadata together. A local `r:` identifier has meaning
in the workspace where its stored response exists. To share geometry, export it
with [io.write](../ops/io.write.md) and [verify it after import](../quickstart.md).

For live updates, use the [workspace event stream](../domains/workspace-events.md).
Always read the saved revision before acting on an event. A later change may have
arrived while an agent was examining the first one.
