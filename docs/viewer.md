# Inspect real CAD files and work with an AI

Use the local viewer when a person needs to point at a feature, compare saved versions, examine an
assembly at a particular pose or review the result of an agent's check. For a numerical question with
an unambiguous model name, a direct measurement through the CLI, MCP or Python is often enough.

The interactive viewer runs on the same machine as the CAD kernel. The browser receives a display mesh
and feature names. Agents can read verified picks, inspect measurements on the original geometry and
answer notes without seeing any pixels. A connected AI client may send information to its provider.
Review what you share with that client.

## Start from a checkout

Install the [CAD package](quickstart.md) in a virtual environment. For STEP and other solids include
the B-rep extra. Build the web assets once with Node.js 22.12 or newer and npm in `viewer/web`.
Return to the project root and launch the viewer.

```sh
cd viewer/web
npm ci
npm run build
cd ../..
cadforai view .
```

The [published package](quickstart.md#install-the-package) already includes the local UI. In that
case run `cadforai view` directly. A WebGL 2 browser is required. Once installed, the real viewer uses bundled scripts
and styles and can run offline. Close the terminal process with Ctrl+C when finished.

| Command | Scope |
| --- | --- |
| `cadforai view` | Resolve the default workspace for this command. |
| `cadforai view "Desk hinge"` | Watch saved models, checks and notes in that project. |
| `cadforai view --home` | Start at Projects. A folder becomes available to following AI clients only after you open or create it. |
| `cadforai view --recent --json` | Read the local recent project IDs, paths and availability. Image data is omitted. |
| `cadforai view --open-recent ID` | Reopen a verified folder from that list. Replace ID with the returned identifier. |
| `cadforai view --new "Desk hinge"` | Create an empty project under your home directory's `CAD_For_AI` folder. Existing names are refused. |
| `cadforai view --sample` | Create and open a fresh gearbox project with saved models and moving parts. |
| `cadforai view bracket.stl` | Inspect one local file in a temporary workspace. |
| `cadforai view . --no-open` | Print a single-use local URL for a browser on the same machine. |
| `cadforai view . --json --lifeline` | Start under another application. Read one JSON record and keep stdin open. |
| `cadforai view --self-test` | Check bundled assets, local HTTP authentication and a real geometry export. |
| `cadforai view --url` | Ask a running project viewer for a fresh browser link. Add a project path or `--port N` to disambiguate. |

Use an ordinary project directory. Avoid a filesystem root or a home directory. A path containing
spaces needs quotes. A startup link expires in ten minutes or on first use. Treat it as a credential.
Do not paste links into issue trackers, AI prompts or logs. Press Enter in an interactive viewer
terminal to obtain a new link. The launcher record contains `url`, `port`, `pid`, `protocol` and
`engine` and the current project instance `id`. In lifeline mode the service exits when
its caller closes stdin.

## Manage local viewers

The browser tab and the local viewer service have separate lifetimes. One service can
serve several tabs. The desktop app owns a separate service per window and closes it
when the window closes. To check before starting another copy, open **Projects → Running
viewers** or choose **Running viewers** in a writable project's side panel. Standalone
file previews do not give access to other viewers.

Each row shows the name, viewer type, current engine version, ID and connection count.
**AI folder** identifies the current project available to following agents. An AI pinned
to its own workspace keeps that workspace. Choose **Refresh** after closing a tab. A
connection may remain visible until the event stream notices the tab has gone away.

Choose **Stop** and review the selection before **Confirm stop**. A running operation,
another attached tab or an unsaved review note can prevent a stop. **Stop idle** selects
up to 64 disconnected browser viewers inactive for at least 30 minutes. The app checks
the same IDs again when you confirm. It leaves newly opened projects alone. Save anything
you want to keep first. Stopping a viewer discards temporary previews. Saved models,
notes, client settings and separate AI processes remain intact.

| Command | Behavior |
| --- | --- |
| `cadforai view --list --json` | Read live viewers without creating one or renewing their timers. Output contains local paths and no login links. Keep it private. |
| `cadforai view --reuse .` | Reuse the browser service for the current project. If a tab is already connected, report it without opening another. If no service matches, start one. |
| `cadforai view --reuse --home` | Match a viewer still at Projects. A viewer that switched to a model no longer matches Home. |
| `cadforai view --reuse . --json` | Request a fresh one-use link even for an attached tab. Check `reused`. A new service stays in the foreground. |
| `cadforai view --stop ID` | Preview a stop for one current ID from the list. A project change invalidates that ID. |
| `cadforai view --stop-idle` | Preview disconnected browser services idle for at least 1,800 seconds. Set `--idle-seconds N` to change this threshold. |
| `cadforai view --stop-all` | Review all local viewers. Connected, busy and desktop sessions are protected. |

Add `--yes` to a stop command to apply it. A new invocation evaluates the current list.
Use individual IDs to restrict a change to previously reviewed sessions. A `stopping` response
means the engine accepted shutdown. Check `--list` again after the workers finish. A viewer
created by an older release may require Ctrl+C in its original terminal.

Use an explicit project path. For a standalone file, give the path to that file.
If several viewers match, supply `--port N` from the list. The reuse option does not
change the existing service's timeout or switch a project's AI ownership. A running service
can have an older engine version than the CLI. Check the version before reusing it.

Ordinary interactive terminal launches keep running until stopped. A new browser viewer
started with `--reuse` or from noninteractive input expires after 30 minutes of inactivity.
Set a positive `--idle-seconds N` when starting a viewer to choose a different limit.
Open event streams and work in progress defer expiry. For a child process that should exit
with its parent, use `--lifeline` and keep its standard input open. This requires a dedicated
process, so it cannot be combined with reuse or an idle limit.

## Choose a project in the browser

Start with `cadforai view --home` to choose a project or `cadforai view .` inside an ordinary
project. With no arguments, a browser launch outside a marked project or pinned environment opens
the picker. The picker leaves the current AI workspace unchanged until you choose a project.
Select **Projects** in the header to reopen it.
On a narrow screen, look for the folder icon beside the project panel button. The current
folder appears at the top of the dialog. Hover over a shortened path to read its full value.

| What the person wants | Control | Effect on files |
| --- | --- | --- |
| Start a design | **New project**, type one folder name, **Create project** | Creates a fresh directory with a minimal `cadforai.json` marker. Existing names are refused. |
| Review another design | **Open folder → Browse**, select a directory and choose **Open this folder**. You can also paste an absolute path and choose **Open project**. | Switches the current viewer to the existing folder. Use the actual directory path without redirects. |
| Inspect a file from elsewhere | **Open file** | Opens a temporary preview in the current project. **Save to project** is a separate action. |
| Explore a working assembly | **Try the sample project** | Creates a separate Gearbox project. An existing Gearbox is preserved and the new name gets a number. |
| Return to an earlier project | Open its card in **Recent projects** | Verifies that the same directory still exists at the saved path before opening it. |

New projects live under `~/CAD_For_AI` by default. Launch with
`cadforai view . --projects-dir "CAD examples"` to choose another parent for projects
created from the dialog. The marker contains `{"cadforai": 1}`. This lets an AI or terminal
started inside an empty project find the correct root even inside another workspace.

The browser stores up to 20 recently opened project folders locally for the current OS user.
Pin a card to keep it near the top. The oldest unpinned entry is discarded first. A card may
show a 320 × 200 image of a project model. Temporary uploads and standalone file previews are
excluded. **Remove** forgets a card and its cached preview. **Clear recents** asks for confirmation
and clears even pinned cards. Both actions leave model files, saved versions and notes intact.
Reopening a folder adds it to the list again. If a folder moved or was replaced, use **Open folder**
and check the new path before continuing.

Choose **System**, **Light** or **Dark** under **Theme**. Turn off **Single-key shortcuts** to
disable letter and number commands while keeping Escape and arrow navigation available.
Preferences persist for this local user across projects. The desktop launcher opens projects
in their own windows through its native File menu. A standalone `cadforai view part.stl` window
stays isolated. Neither exposes the browser's recent-project list.

Choose **Shortcuts** or press **?** for the keyboard guide. **Model orientation** offers all
six faces, twelve edges and eight corners. Select a direction and choose **Fit view**. With
the cube focused, use the arrow keys to reach an edge or corner and press Enter to fit the model.

In a short window, open **Model orientation** and use **End** to reach the last corner.
Press **Enter** to choose it, then **Fit view**. On a desktop with a mouse or keyboard,
long lists scroll inside the window. **Escape** closes the open list and returns focus to
its control. Touch input, high-contrast settings or a different browser can use the system menu.

The desktop app sizes **Projects** and model windows for the available screen before
opening them. You can place the viewer beside an AI client. On a small display, scroll
**Details** to see fields below the tabs. When the model area is short, the section
controls move to the left and the view buttons stay beside the model tools. Use
**Focus mode** to inspect geometry without the panels. Press **Escape** to return.

### What a switch means to an AI

One browser service has one active project. After a successful switch, the switching tab reloads
with a new session. Other tabs on the same service disconnect. Unused startup links expire.
Obtain a new link before opening another tab. To keep two projects live at once, run separate
viewer processes. Save or copy unfinished note text before leaving a project.

A following AI client can change folders on its next request. If it has been working recently
elsewhere, check the AI panel and confirm any move deliberately. A client pinned to a workspace
keeps that pin. The [workspace guide](domains/viewer-follow.md) explains the precedence rules.
Before saving a change, call `cad_show` with `{"ref":"ws","path":"root"}` and compare the result
to the folder the person chose. Read `viewer.selection` and `viewer.notes` again in that folder.
Two distinct projects can both contain a model called `plate@v1`.

If a sync client changes a note, selection or saved view while you save, the viewer checks
the current document again before replacing it. On a conflict, copy any unsaved text, reload
and review the other edit. Keep a synced project open for editing on one computer at a time.
Offline copies can diverge even when their revision numbers match. The viewer cannot merge them.
If the disk fills up, free space and reopen the project to check the last saved revision.

The browser asks before abandoning an unfinished note. If a new model revision arrives while
you type, the note stays attached to the version you were reviewing. Save it before choosing
**Follow latest**. While you drag the camera or a joint, model swaps wait for the pointer release.
The viewer keeps a manually adjusted assembly pose across revisions if all the affected joints
are still free and the values remain in range. Otherwise the updated home pose is used.
When the same model changes, the viewer keeps hidden parts by name, the explode amount and
the current selection filter where supported. The previous revision stays visible with a
loading label while the replacement arrives. Picking is paused during the swap. Select a face
again to share its location on the new version. An old signed selection refers to the version
it was made on.

If another model arrives, **Show** opens it as the main model. **Add to view** keeps your
current model, selection and any unsaved note. It adds a translucent reference pinned to
the revision named in the notice. The camera fits both models. Check **Project panel →
Reference models** to hide or remove a reference. A later save leaves the reference on
the original revision. The notice stays while it has keyboard focus or the pointer is
over it. Otherwise it disappears after ten seconds. **New** or **Updated** remains beside
the latest unseen save in the project panel for this tab, including after dismissal.
Switching to that revision or displaying it as a reference clears the marker.

If you pan away from all visible parts, choose **Fit** beside **Model out of view** or
press **F**. A live revision can also move completely outside a manually adjusted view.
The viewer leaves that camera in place until you choose a new view. An orientation
chosen on the cube continues to fit the model. The hint uses each visible part's
bounding box. A section cut, hidden parts or a large opening between faces within
one bounding box can still leave an empty display. Check **Show all parts** and the
section settings if fitting alone leaves the display empty.

While a model opens, the viewer shows the current step and elapsed seconds. The transfer
meter shows received bytes and a total when the engine supplies a length. It cannot
predict how long geometry preparation will take.

- Use **Cancel loading** to stop waiting, then **Retry** to start again. Choosing another
  model also stops the previous display request. Switching away from a running inspection
  releases its analysis worker.
- If an update arrives while you are working, **Cancel loading** pins the previous revision
  when it is still available. Its picks stay with that revision. **Retry update** resumes
  following the requested model. Verify the displayed revision before asking an agent to edit.
- **Cancel import** abandons an incoming temporary file. The original stays untouched.
  An already received temporary copy can remain until you close the viewer. During export
  or slicing, **Cancel** closes that request and suppresses a late download.
- Disconnecting a browser does not cancel writes already submitted. Check the version history
  and notes before you retry a save.

Large assemblies, complex solids and dense meshes can appear first as a coarse preview. You
can orbit and zoom while the detailed display loads. **Cancel loading** leaves the preview
open. Choose **Load detail** to resume at the same camera angle. Selection, measurement, export and slicing
become available when the viewer has verified the matching revision. A cached detailed display
opens directly. Export and slice always use the source geometry.

When you switch between saved versions, this tab can reuse the two most recent large displays
of the same model and their picking indexes. The engine resolves the revision each time.
The viewer checks the model hash and display quality before reusing geometry. Changing
models or projects clears this cache. It stays in memory and excludes standalone file previews.

Open the keyboard guide in the footer and expand **Third-party notices** to read the
licenses for the libraries included in the web viewer. The notices load from the local
installation. You can scroll or select the text without opening an external site.

If the graphics device resets, wait for the recovery notice to clear. The viewer keeps the
camera and section settings. Copy any draft before reloading the window. If the startup screen
reports that WebGL 2 is unavailable, enable hardware acceleration and choose **Retry 3D view**,
or start the viewer in another supported browser. The CAD engine can still run measurements
through the CLI or MCP without a graphics context.

A damaged model index, selection or notes record can make a project open read-only. When
switching folders, a failed check leaves your existing project open. Back up the affected
folder before restoring its records. A raw file preview can still help you identify the part.

## Try a complete project

Use `cadforai view --sample` to try the workflow without supplying a file. The command creates
a folder named **Gearbox**, adding a number if needed. To choose another parent directory,
use `cadforai view --sample --projects-dir "CAD examples"`. The same option works with
`--new NAME`. A program using `--json` receives the newly created path in `project`.
In an existing empty workspace, **Create sample models here** writes the same example into
that workspace. It refuses to modify a project that already has saved models.

1. Select **gearbox**. The lid starts at 65°. Move **hinge** to 0° to close it or 110° to open
   it fully. The two outer knuckles are part of the base. The middle knuckle turns with the lid
   around the stationary **hinge_pin**. In the front view, toggle **hinge_pin** in the project
   panel to reveal the aligned bores. Switch it back on and use **Reset pose** to return to 65°.
   Play **input** to drive the 18-tooth pinion. The 36-tooth wheel turns in the opposite direction
   at half the speed. Hide the lid and choose the top view. Each gear turns around a post
   on the base. Click the centre of either bore to select the fixed axle. Hide **pinion**
   and **wheel** to see the posts and their shoulders. To find them by name, open
   **Browse faces** and filter for `_axle`. Restore all parts before reviewing a motion.
2. Select **plate**. Compare its two revisions with 5 mm and 6 mm through holes. Pick a
   hole wall and read the measured diameter and fit residual.
3. If the B-rep kernel is installed, select **bracket**. Section at Z = 4 mm and choose
   **Analyze**. The result should contain one region, one hole and about 2,318.03 mm² of material.
4. Open a terminal in the sample project. Run `cadforai asm.bom asm=gearbox@v1` or
   `cadforai model.diff a=plate@v1 b=plate@v2`. An agent can read the same models by name.

The hinge has a 3 mm pin, 3.6 mm bores and a nominal 0.4 mm gap between neighboring knuckles.
The two 4.4 mm posts are part of the base. Each 5 mm gear bore has 0.30 mm nominal radial
clearance. The home pose leaves 0.25 mm above each shoulder and 0.50 mm from the axle tips
to the closed lid. The posts have a lead-in bevel and no retaining heads. With the lid fully
open, the gears can lift off. The viewer shows prescribed joint motion and does not simulate
gravity or bearing wear.
These are example dimensions. Check the manufacturing process and tolerances before printing.
Use `cadforai asm.interference asm=gearbox@v1 pose='{"hinge":0}'` in PowerShell or a POSIX shell
to check the closed assembly. Use the revision shown in your viewer. An older four-part sample
has only a virtual pivot. An earlier five-part sample can have the hinge without the gear posts.
**Projects → Try the sample project** creates a fresh five-part assembly without changing
earlier projects.

An agent can inspect the same two faces and check the moving parts with the following
calls in the new sample project. Use the version in the viewer. The Python, CLI and
MCP interfaces use the same operation names and parameters.

```sh
cadforai model.faces model=gearbox@v1 select=base/pinion_axle.post
cadforai model.faces model=gearbox@v1 select=base/wheel_axle.post
cadforai asm.interference asm=gearbox@v1 pose='{"hinge":0,"input":90}' pairs='[["base","pinion"],["base","wheel"]]'
```

In the last call, expect 0.25 mm minimum separation and zero overlap for the requested
pairs. The smallest separation across **all** pairs is different because the gear teeth
are closer together. One pose cannot establish clearance over an entire motion.

### Inspect generated parts

The project panel groups new intermediate models saved by part generators under
**Construction steps**. Expand the group to inspect an earlier shape, then
choose the finished assembly to return to its motion controls. The grouping
keeps every saved revision and does not rely on a filename alone. Models from
older projects without this metadata remain visible as before.

When a generator creates the first models in an empty project, the viewer can open
the finished assembly directly. It receives the base, lid and assembly names together.
If you are already reviewing a model, your current selection stays in place. Choose
the new assembly under **Models** to inspect its joints. See
[related output versions](domains/workspace-events.md#read-related-outputs-together).

For a [sliding enclosure](domains/print-in-place-and-generators.md#replay-a-sliding-lid)
select the assembly and use **Details → Motion**. Drag **lid slide** or press
**Play** to withdraw the lid. **Reset pose** closes it. Use **Fit model** if
the withdrawn lid extends beyond the current frame. The base and lid remain
separate outputs for export and print-bed preparation.

The sample uses `calc.gear_pair` for the 27 mm spacing and −0.5 coupling. Its two
`std.gear` meshes request a 0.0001 mm interpolation target on the tooth flanks so
the sample opens quickly. The normal generator default remains 0.000001 mm. These
are interpolation targets for ideal geometry. See [standard parts](domains/standard-parts-and-fits.md#gears-and-springs)
for limits and the geometry settings.

## Prepare a print bed

Open a saved solid or assembly in a writable project. Choose **Prepare** beside **Export**
or **Slice → Arrange on print bed**. For a standalone file, save a copy into a project first.
The print bed uses the same checked layout as the [MCP plate workflow](domains/slicing.md#prepare-a-print-bed).

1. Pick a part on the bed or choose it from **Parts on bed**. A mechanical assembly starts
   with its components separated in their local orientations. The mechanical model, its
   current pose and every prior revision remain intact.
2. Drag the part or enter the X and Y coordinates of its footprint centre in millimeters.
   The origin is at the lower left in **Top** view. **Centre** puts the selected part at the
   bed centre. Drag the background in **3D** view to orbit. Zoom or fit just the selected part
   if it is small. **Fit bed** restores the complete layout.
3. Use **Lay on face** to click a flat outside face, or choose it from **Flat faces**.
   You can also enter rotations about X, Y and Z in degrees or use the quarter-turn controls.
   The lowest point on the part always drops to Z zero. Inspect adhesion and support needs
   independently, especially if a part rests on an edge or a curved surface.
4. Choose **Add part** to include another saved revision or an individual component. You can
   duplicate an item or remove it from this layout. A newly added item starts at the centre
   until you move it or choose **Auto-arrange**. **Undo plate edit** and **Redo plate edit**
   cover the last 50 layout changes. The plate name is separate. If you undo every change
   back to the opening layout and restore the original name, you can close without a discard
   prompt. If older changes have left the undo history, the prompt stays.
5. Check the build volume, part gap and edge margin. Use **New printer** to save a
   [named project profile](domains/slicing.md#save-a-project-printer-for-the-viewer-and-mcp)
   that a connected AI can select. The dashed line marks the edge margin.
   **Auto-arrange** moves all parts, with optional 90° turns. Projected overlaps, touching
   outlines, insufficient gaps and out-of-bounds parts are shown in red. Resolve them before
   saving. **Layout fits** covers geometry only. Check the machine, brims and supports too.
6. Give the plate a unique name. Choose **Save plate**, **Save & export** or **Save & slice**.
   The latter two save the plate first, then open a separate dialog for review. Cancelling that
   dialog leaves the saved plate available. A plate can also be reopened with **Edit bed**.

Saving an edit under the existing plate name records a new version if the geometry or rules
changed. Use another name for a separate copy. If another window has updated the same plate,
the editor keeps your draft and asks you to save a separate copy or reopen the latest version.
A whole plate keeps its saved coordinates when sliced. Choosing just one component in **Slice**
centres it separately. Ask an agent to use the exact saved plate reference, such as `tray@v2`.

## Export or slice a model

These controls are in the top bar of both the local browser and desktop viewer. On a narrow
screen look for the download arrow and printer icons. Open a solid, surface, mesh or assembly
first. A standalone file can be exported or sliced without adding it to a project.

1. Select the model and revision. For an assembly, set the joints to the desired position.
   Opening **Export** or **Slice** pauses motion and captures the displayed revision and pose.
2. Choose **Geometry** for assemblies. You can export the entire assembly or one part. The
   viewer preselects a picked part or the only visible part. Check the selection before saving.
   A whole assembly includes hidden components. Exploded spacing, reference models, clipping
   planes, highlights and annotations are excluded. The engine uses the original geometry.
3. Choose **Export → STL → Download STL** for one mesh in millimeters, or **Export → 3MF →
   Download 3MF** to retain millimeter units and individual placed parts. The file contains
   geometry. Joint definitions, CAD sidecars and printer settings stay out of the download.
4. Choose **Slice** to run an installed OrcaSlicer or PrusaSlicer locally. Select one component
   if the parts should be printed separately. Slicing an assembly keeps the parts in their
   relative positions. It does not spread them across the bed. The dialog lists applications
   detected in standard installation locations. For a portable installation open **File →
   Projects and Recents → Local slicers** in the desktop app. Test the selected executable,
   confirm the reported version and reopen the project. See the [local slicer setup guide](domains/slicing.md#launch-the-viewer-with-a-portable-slicer)
   for terminal and browser choices.
5. Review the preview settings. The default uses PLA, a 0.4 mm nozzle, 0.2 mm layers, 15% infill
   and a 220 × 220 × 250 mm build volume. Choose a bundled or project printer, material and process.
   Review the layer height, infill, walls, shells, support and brim. Changing a setting clears the
   previous output. Click **Slice with OrcaSlicer** or
   **Slice with PrusaSlicer**. Check any warnings and available estimates for layers, time
   and filament. Choose **Save G-code** to download the local preview. The app does not contact
   a printer. Verify the toolpath and machine-specific settings in your slicer before printing.

The browser uses its download settings. The desktop app asks for a destination in the system
Save dialog. Cancelling leaves the model unchanged. For custom profiles and repeatable comparisons,
follow the [MCP printing workflow](agent-guide.md#export-stl-slice-and-check-g-code-over-mcp).

### Inspect the actual toolpath

After slicing, choose **Inspect layers**. Move through the stack with the layer slider or arrow
buttons. **Moves** replays part of the current layer. Toggle the legend to isolate walls, infill,
surfaces, bridges, support, travel and filament retract or restore moves. The per-layer count
includes both directions. The whole-print count uses `gcode.stats` rules, counting one
retraction per retract block or G10 command. The drawing shows XY in the plate frame. The
layer number is the position in the preview. Use **G-code layer index** and Z in millimeters
to coordinate with the engine. A layer with only travel moves has no extrusion to display.

Read **Fill check** alongside the selected layer. A 40-layer print may have just seven layers
that can be compared to solid CAD volume. Sparse infill and bridges may be excluded. First layers,
shells and narrow regions have special handling. **Layers below 95%** appears for compared
layers below that ratio. Check the given reason and any missing layers before drawing conclusions.
Open **Exclusions and exceptions** to see how many layers share each reason. Choose a reason
to display the first matching layer. The saved AI prompt follows the selected layer's index
and Z. A layer with both sparse infill and a bridge appears in a single combined group.
If all compared layers have exceptions, the minimum is unavailable. A one-layer
print can therefore show **Incomplete** even with a ratio. Review the slicer, material and
actual machine separately.

Slice the same version, component and pose again with other settings, then open **Inspect layers**
and **Compare slices**. Choose another preview to compare layer count, estimated time, filament,
warnings, fill coverage and changed profile settings. A missing estimate is labeled **Unknown**.
Use **Settings ID** to match results to the configuration in each saved report.

The viewer retains up to four previews per open project session, subject to a combined 1 GiB limit.
The interactive view supports up to six million moves and 20,000 layers. If the preview cannot be
prepared, the verified G-code download remains available. Re-slice if a preview expires.

### Give a saved slice to an agent

Choose **Save slice to project** in layer review for a saved model in a writable project.
The viewer checks the pinned revision and writes a new folder. It includes the posed
`source.stl` in millimeters, `preview.gcode`, `report.json` and, when available, `layers.csv`.
The report records the source version and hash, requested part and pose when present, model-to-plate
transform, effective settings, slicer version, warnings, fill summary and SHA-256 checksums.
Saving a slice never moves a newer revision back to the version that was sliced.

Open **Review prompt** or choose **Copy AI review prompt**. Paste it into a client using this project.
Only the selected text goes to the clipboard. Saving a preview does not contact an AI or printer.
An ordinary G-code download stays wherever you saved it. For the AI to reproduce the comparison,
follow the [saved slice workflow](agent-guide.md#review-a-slice-saved-by-the-viewer).

## Delete and recover models or parts

In the **Project panel**, use the eye to hide an assembly part temporarily. For a saved change
use the trash icon next to a part or model. Review the name and revision in the confirmation.
These controls require a writable project. The viewer never deletes an original CAD file.

- **Remove part** creates a new revision of the assembly without that instance, its attached
  joints or their dependent motion links. Earlier revisions remain available. Select the old
  revision and choose **Restore as new revision → Restore revision** to bring it back. Removal
  requires the latest revision and at least one remaining part.
- **Delete model → Move to Trash** removes the saved name from the active model list and retains
  the complete version history. Open **Trash** in the project panel and choose **Restore** to
  bring it back. The name stays reserved. Exact pinned references remain resolvable. Trash is
  recoverable storage and does not securely erase data or reclaim space.
- If an agent saved a newer revision while you were reviewing a change, reopen the dialog and
  check the new revision. A stale request cannot delete the replacement.

## From file to shared model

For a quick visual check choose **Open model**, drag a file over the viewer or select a project file.
The importer handles STL, STEP/STP, BREP, IGES/IGS, 3MF, OBJ, GLB, glTF, PLY, OFF, DXF, XYZ and PTS through the
installed readers. Support depends on geometry kind and installed extras. A file preview doesn't
create a saved version or overwrite the input. A project can hold up to 25 temporary uploads
of 512 MiB each with a combined limit of 2 GiB. Generated display data has a separate cache
of up to 128 displays and 2 GiB. The engine keeps files in use until their transfers finish.
Confirm the units on unitless files. For an unsupported scene use `io.info`
and `measure.summary` to inspect it in the engine.

To share a part, open a terminal in a writable project containing `bracket.stl` and run the following.

```sh
cadforai io.read path=bracket.stl save_as=bracket
cadforai measure.bbox model=bracket
cadforai view .
```

In an existing writable project you can also open a file preview, inspect its dimensions, then
choose **Save to project** in **Details**. Choose a new lowercase model name and select **Save model**.
The new model uses the geometry and millimeter scale shown in the preview. The viewer checks the
displayed geometry again before saving. For unitless data in other units, use `io.read` with
explicit units instead. An existing model name is refused so an import cannot replace your work.
Opening a standalone file outside a project starts in read-only mode. In the browser you
can explicitly copy the preview to a new project without modifying the original.

For a first run with no input file, create a named test part instead.

```sh
cadforai mesh.primitive shape=box size_mm=[22,18,8] feature=foot save_as=foot
cadforai view .
```

Select the saved model under **Models**. Each new save under the same name creates a revision.
The timeline shows the revision and the operation that created it. Use **Previous revision**
or **Next revision**, or choose a version from the list. For a long operation name, open
the list or hover over the selected version for the full label.

Choose **Follow latest** to return to the newest version and resume live changes. On a
narrow model area this button moves below the selector so it stays usable with **Details**
open. A selection on an older version keeps that explicit version. Reselect the face on
the new geometry before applying an edit to it.

With two or more versions, choose **Revision previews** beside the arrows or find it in
the command palette. The viewer loads six previews at a time, newest first. Each picture
fits its own model. Use **Compare** for changes at the same scale. The gallery holds its
place if another save arrives. Close and reopen it to refresh the list. Selecting a
thumbnail pins that revision. If a thumbnail cannot load, the revision number still works
as long as that revision is available.

To return to older geometry, select an earlier version, choose **Restore as new revision** in
**Details** and confirm **Restore revision**. The project keeps the intervening versions and
notes. The viewer rejects the request if the latest revision changed during review. Restoring
geometry that is already current reuses the latest version.

### Preview safely and keep the result

The folder picker shows subdirectories and supported local CAD files. Type part of a name to
filter the current listing. For a folder with more than 1,000 entries, enter a full path instead.
Choose a file to preview it. A file opened from the picker starts a read-only view. Files dropped
on the startup screen use temporary storage. To keep the geometry, select **Details → Copy into
a new project**, choose a new project name and select **Create and open**. The first named model
is `part@v1`. Recheck the dimensions, especially for files with no unit declaration.

In the viewer, GLB and glTF must use embedded resources. Export a self-contained GLB if an
external buffer or image is required. OBJ geometry is displayed without external MTL files.
The original file remains on disk and does not receive a workspace or generated sidecars.
If the source changed after it was displayed, reopen it before importing.

### Compare two saved solids

When **Follow latest** receives a new solid revision, a short-lived change summary compares
the new mesh or B-rep with the version you were actually viewing. Blue marks moved or resized
faces and green marks new faces. The summary includes the removed count. Close the summary
to clear its highlights. The comparison runs separately from display loading and a new save
can cancel an older comparison. A failed comparison never replaces the model on screen.

Choose **Review side by side** in the summary, or **Side by side** after selecting a comparison
in Details. Both solids share a camera, coordinate origin and scale. The models stack vertically
on a narrow screen. Turn **Highlight differences** off to inspect plain geometry. With highlights
on, the earlier pane shows removed faces in red, the current pane shows additions in green and
both show modifications in blue when names correspond. Use **Fit both** to include the combined
extent. With the comparison focused, arrows orbit, plus and minus zoom and Home fits the last
chosen orientation. The comparison keeps its original revisions if an agent saves again.
It never sends a selection. Return to the main viewport to select or annotate geometry.

Choose **Swipe** to align the two revisions in one viewport. Drag the divider to reveal
the earlier revision on the left and the later one on the right. Only the visible area
changes as you drag. Zoom and orientation stay shared. Focus the divider and use arrow
keys for 1% steps, Shift and an arrow or Page Up and Page Down for 10%, and Home or End
to see one revision. Double-click to return to the center. Choose **Swipe** again to
return to separate panes.

Open **Details** on a saved mesh or B-rep with at least two revisions. In **Compare with** choose
the other version. The current model stays in its own coordinates. The orange overlay is the
comparison version. Blue marks faces that moved or changed trim. Green marks additions. Switch
between either version and the overlay to check a hidden change. Picking is enabled on the current
geometry only. Use **Close comparison** to return to the ordinary view.

Use **Blink revisions** to alternate the two states. Expand **Moved**, **Resized**, **Added**
or **Removed** faces to focus a change. The lists show displacement in mm or a signed area
change in mm² when available. A removed face appears in red on the comparison revision.
It is read-only. Open that revision to select the old face or share it with an agent. The
**Export** and **Slice** buttons always use the active revision, even in comparison mode.
For different models in common coordinates, use **Reference models → Add** in the project
panel. The translucent reference is pinned to its version. Toggle its eye to check alignment,
or remove it to release the geometry. Selections, notes and measurements target the main model.
Use an assembly and `asm.interference` to measure a gap between different parts.

The measured changes come from [model.diff](ops/model.diff.md) on the original models. Subtract
the comparison version from the displayed version. For example, a 22 × 18 × 8 mm box reduced to
4 mm high has a volume change of −1,584 mm³. To reproduce that direction with an agent, use
`cadforai model.diff a=foot@v1 b=foot@v3` with the actual versions in your workspace. Check the
reported tolerance and method. Comparing a mesh with a solid uses tessellation. Name matching
and geometric fingerprints can be ambiguous after a topology change.

## Inspect geometry

Press **Ctrl+K**, **⌘K** or **/** to search local commands. You can also use the search
button below the cube. Search by an action, a model name, a pinned revision such as
`foot@v1` or a face such as `foot.top`. Arrow keys move through the results and Enter selects
the highlighted row. Escape closes the list. A face command focuses the camera without
claiming a new human selection. Click the face to share it.

Open **Shortcuts → Mouse controls** for three drag layouts. The default uses left-button orbit
and right-button pan. You can reverse these or reserve the middle button for orbit and use the
right button to pan. A left click still selects geometry. The scroll wheel zooms in all three.
Project windows remember the preference for this user. An isolated file preview keeps a change
only for that window.

| Action | How to use it |
| --- | --- |
| Orbit, pan and zoom | Drag to orbit, right-drag or Shift-drag to pan and use the wheel to zoom. |
| Center on a side or angle | Click a face, an edge or a corner of the orientation cube. The view fits the visible model in that direction. |
| Reframe | Double-click a surface to center the orbit on that point. Double-click empty space or press **F** to fit. Use **Home view** for the initial diagonal view. |
| Fit selection | After selecting a part or face, press **.** or choose **Fit selection** under Details. For a point the command centres the orbit pivot at the picked location. |
| Projection | Press **5** for orthographic or perspective. With the viewport focused, **1**, **3**, **7** and **0** select front, right, top and home. |
| Select | Click a visible face. Inspect its name, point, area and radius when available. Copy the reference for use in a tool. |
| Select by name | Expand **Browse faces**, filter by part, feature or surface and choose a face. **Focus on face** changes the camera. The list works with the keyboard. |
| Selection filter | In **Details**, choose Smart, Faces, Edges, Vertices or Parts. Availability depends on the loaded geometry. Alt-click can select an assembly part. |
| Measure | Press **M** and click two surface points. The distance is in mm on the displayed mesh. Use `measure.distance` on the original model for design decisions. |
| Section | Press **S**, choose X, Y or Z, adjust the position, then **Flip** to see the other half. Caps show cut material. A point on a cap is a display location and has no original CAD face. |
| Section box | Press **S** and choose **Box**, or search for **Section box** in the command palette. **Adjust limits** opens six sliders and coordinate fields in Details. Enter millimetres and press Enter. **Reset box** returns to the central 70% of each axis. **Full size** restores the outer faces. |
| Visibility | **X** toggles X-ray, **E** edges and **G** the grid. A reduced mesh may omit precise face information. |
| Reflections | Under **Details → Surface**, choose **Studio lighting** or **Zebra stripes**. Rotate the light or the model to inspect a transition between faces. |
| Motion | Enter a joint position under **Details**, press Enter, or use the slider. Min and Max jump to the ends. Arrow keys move by one unit and Shift multiplies the step by ten. Play, pause or reset. Driven values follow the displayed ratio. |
| Parts | Click a part to toggle it or choose **Only** to isolate it. **Show all parts** restores the assembly. Explode separates instances for inspection without saving a new pose. |
| Reports | Open **Checks** and select a result for the displayed revision. Use **Show this pose** when the result recorded a joint position. |
| Notes | Press **P**, pick a face, enter the request and choose **Save note**. Reopen **Notes** to read an answer or mark a request done. |
| Export an image | In **Details**, choose **Copy image** or **Save PNG**. The download is named `cad-view.png`. |

For extra depth cues, choose **Details → Ambient occlusion**, or search for that name
in the command palette. When the model stops moving, nearby visible surfaces darken
recesses. The effect uses the current camera and can miss occluded surfaces. It pauses
in X-ray, section, exploded, reference and comparison views, during surface analysis
and while zebra stripes are visible.
This optional lighting does not change dimensions, exports or selection. It starts off.

Switch panels with the header buttons on small screens. Escape clears the tool. A missing property
means it isn't available for this pick. Display triangles may be simplified. A point measurement,
an animated movement and a picture of two parts do not establish clearance or manufacturability.
Run `asm.interference` or `asm.sweep` and review the reported assumptions and samples.

After two face picks, **Show nearest points** displays the points that determine the minimum
distance. **Show centers** uses the available face reference points. **Show picked points**
restores the original click locations. The three distances can differ even on the same model.

Pins are tied to the model version and assembly pose. Open verified notes use numbers and located
findings use letters. Hide a part to hide its attached labels. Clicking a label goes to the note
or finding. Use **Notes → Show pins on the model** to toggle the markers. Check the note list for
items on other versions, positions outside the current view and entries awaiting verification.

Choose **Reply** on a verified pin to ask a follow-up. **Save follow-up** keeps the original
question, reopens the note and adds your message to the same signed conversation. An AI can
read it when asked to review the project. Saving a note does not contact an AI service.
The two most recent messages stay visible. Expand **earlier messages** for the rest.
**Edit** replaces the question text and keeps earlier messages. Use **Reply** to preserve
the exact wording of the original question. **Mark done** closes the pin without removing it.

After confirming **Delete**, choose **Undo deletion** in Notes to restore the original signed
note, including its number, revision, pose, conversation and status. Undo is available in the deleting
tab for up to five minutes while the same viewer worker stays open. It keeps up to 20 recent
deletions in memory. Deleted content is absent from the project's note list and agent queries.
If the model has moved to Trash, restore it first. An expired undo cannot recreate a note.

When someone edits or replies to the same note in a second window, the viewer keeps your draft and shows
the current saved text. Review the two versions before saving. Changes to other notes do not
prevent saving your own. If the model goes to Trash mid-draft, restore the model or copy your
draft before leaving. If a replacement fails to load, the last usable revision remains labeled
on screen. **Retry update** requests the replacement again.

An agent can send a [five-minute callout](domains/viewer-follow.md) with `viewer.focus`.
Choose **Show** to review the pinned face, dimension or finding, or **Dismiss** to close the card.
Showing it does not identify it as a new human selection. A retrieval label indicates that a
local operation fetched the matching version of a selection, note or excerpt. It cannot confirm
that the agent understood or resolved a concern.

To see an exact pair of measured points, ask your AI to
[show a measured distance](domains/viewer-follow.md#show-a-measured-distance). **Show** returns
to the measured pose and frames both endpoints. **Checks → Show dimension** replays it. The
panel includes the operation's uncertainty when available. Moving a joint, isolating a part
or exploding the assembly clears the dimension. The number refers to the measured pose.

**Project panel → AI workspace → Follow AI camera** starts off. Enable it in the active AI
project to let new face, point and saved camera requests orient this tab. The revision,
assembly pose and human selection stay yours. Requests that arrive while editing a note,
dragging, playing motion, using a cut or working in a dialog wait for an explicit **Show**.
Reports, other poses and other revisions also require **Show**. **Stop following** on the
card or the checkbox turns this off. Changing revisions or the active project resets it.

Selecting a finding in a writable project also sends its report ID, letter, diagnostic code and
available location to the local workspace. Ask the agent to read `viewer.selection` and check
`verified`, `active`, `model` and `pose` before using a reference such as `r:ID/A`. The ID refers
to the saved report. The letter chooses a finding within that report. In **Checks**, motion
reports show the closest pair, minimum gap, maximum overlap and number of poses when available.
Use **Show this pose** to inspect the recorded position before changing a dimension.

For a motion sweep, **Show first contact** opens the earliest detected touching position in
travel order. **Show first overlap** opens the first sample with positive shared volume
and identifies the pair. A slider can touch its rail from the start and only later collide
with a stop. The overlap button appears only when the report includes that event.
**Show this pose** opens the closest measured position, which may have a larger overlap.
The panel lists the actual largest joint steps and the lower bound on mesh separation.
If any intervals remain unresolved, **Show interval start** and **Show interval end** let you
inspect a pair that may come closer between samples. Ask your AI to
[recheck the interval](domains/assemblies-and-calculators.md#recheck-an-unresolved-interval)
on the same revision. A check can be incomplete even if every sampled pose has zero overlap.

An exported PNG contains the rendered viewport at device resolution, including its camera,
visibility, background and visible geometry. The viewer omits the surrounding HTML such as
folder paths, sidebars, notes and the orientation cube. If clipboard access is unavailable,
use **Save PNG**. Review the image before sharing. A visible part can itself be confidential.
For an AI that needs dimensions, provide the workspace, version, pose and a measurement from
the original geometry. A screenshot alone cannot establish scale or tolerance.

**Save PNG** uses the viewer. The optional [`view.render`](ops/view.render.md) operation
uses PyVista to generate specified directions for an agent. The standard offline kit
provides [`view.ascii`](ops/view.ascii.md) for text previews. For scripted PNGs in a
separate development checkout, run `uv pip install -e ".[mcp,render]"` and check
`cadforai describe view.render --format json` in that environment.

### Inspect surface reflections

Open a mesh, solid, surface or assembly and choose **Details → Surface**. You can also
search for any of the three modes in the command palette.

1. Choose **Studio lighting** to see a soft highlight move over curves and edges.
   Adjust **Light angle** from −180° to 180°. For a useful comparison, leave the
   camera still and move the highlight across the join between two surfaces.
2. Choose **Zebra stripes** and start with a low **Stripe density**. Orbit until a
   stripe crosses the join. Increase the density from 3 toward 24 to see finer changes.
   Use the arrow keys to adjust either slider. Home and End go to its limits.
3. Use **Reset appearance** to return to **CAD shading**, 25° and density 8. Choosing
   **CAD shading** in the list keeps the last angle and density for the next inspection.
   The independent **Ambient occlusion** setting resumes when stripes disappear.

The bands use the surface normals of the displayed triangles. A change in the bands
can come from the shape, a coarse mesh or a change in how the normals were calculated.
Check the source geometry before deciding that a join needs work. These reflections
cannot certify curvature continuity, tolerances or the finish of a printed part.

X-ray, comparison overlays and analysis maps temporarily take precedence over the lights.
You can still select faces, use a section and save a PNG with the lighting in view.
Changing the lights leaves dimensions, CAD files, print exports and toolpaths unchanged.

### Inspect print maps

In **Details → Print maps** choose **Wall thickness** or **Layer overhangs**, then **Calculate map**.
You can also find either check in the command palette. Open a solid or a checked print plate.
For a plate, show all parts and reset exploded spacing first. For a mechanical assembly, use
**Prepare** to make an explicit layout. A section plane clips the illustration only.

- **Wall thickness** samples inward rays on the original geometry. Enter the limit in mm and
  choose 2,000, 10,000 or 30,000 samples. Red is below the limit, amber spans the next 25%
  and teal marks thicker samples. Gaps between samples are unmeasured. Use **Centre thinnest
  sample** to change the orbit pivot to the reported minimum. Appearance changes with zoom,
  while the measured values remain fixed.
- **Layer overhangs** uses the FDM layer check with a 0.4 or 0.6 mm nozzle and the corresponding
  standard layer height. Set the angle from vertical. Red regions show the projected layer
  additions beyond the allowed offset. Inspect all layers together or select one affected
  layer. These layer numbers start at 1. The FDM verdict also considers issues beyond overhangs.
- **Show through solid** reveals regions on the far side. Turn it off to use normal depth testing.
  **Clear map** removes the overlay. **Cancel check** stops a pending request. Switching revisions
  discards the old results so they cannot be applied to another model.

For a saved model, **Copy check for AI** prepares instructions with the exact reference and
settings. The agent can request [wall samples](domains/measurement-advanced.md#inspect-wall-samples)
or [overhang triangles](domains/manufacturing-checks.md#map-the-overhangs) as a CSV. These files
are opt-in. The viewer's analysis runs in temporary storage and does not change model history.

### Save and replay a view

On a saved project model, choose the bookmark beneath the view cube or press **V**.
This pauses motion and captures the model revision, camera, projection, zoom, joint values,
hidden components, explode fraction, grid, edges, X-ray, section settings, surface mode,
light angle, stripe density and ambient occlusion. Box limits are
saved as fractions of the posed model bounds. A pick on a hatched cap reports a point at
the cut, even if the whole box lies inside the solid. Clipping changes the display only.
Model measurements, saved geometry, exports and slicing still use the full source. Enter a name
and choose **Save view**. This creates a signed bookmark without changing the model.
The project stores up to 100 views. It does not store a screenshot, a live selection,
reference overlays, an open dialog or an unsaved note in a view.

Choose **Open view** to return to the recorded revision. A view stays attached to its original
geometry if someone saves a newer version. If you change window size or panel widths, the
visible area can change. **Copy for AI** prepares a prompt with the view ID. The agent can
read [`viewer.views`](ops/viewer.views.md) and suggest the view using `viewer.focus`.
Choose **Show** to apply the recorded display settings. Even with **Follow AI camera**
enabled, a camera move alone keeps your lighting. Opening a bookmark created before
lighting was recorded restores CAD shading with ambient occlusion off. Replaying a view
never invents a new human selection.

Views from Trash reappear when you restore their model. A bookmark is not a geometry backup.
If the underlying revision is removed by garbage collection, the view is marked unavailable.
Views copied from another folder or signed by another user are excluded. Deleting a view
requires confirmation and leaves the saved geometry intact.

Choose **Focus mode** or press **Z** to hide the side panels and toolbars. Use the same
control, **Z** or Escape to bring them back. Focus mode preserves the camera and current pose.

### Inspect draft angles

Open a single saved solid or a local model. Choose **Details → Print maps** and change
**Inspection** to **Draft angles**. Choose a pull direction along a positive or negative
axis and enter a required angle greater than 0° and at most 90°. Choose **Calculate map**.
The map uses the original version of the solid. A preview, a decimated display or a
multi-part plate requires opening the individual part at full detail.

| Color | Meaning across the whole face |
| --- | --- |
| Teal | The face meets the requirement toward the selected pull direction. |
| Blue | The face meets the same absolute requirement in the opposite direction. |
| Red | The absolute angle stays below the requirement. |
| Amber | The signed angle range spans more than one category. |

The inspector shows the smallest absolute angle and the measured surface areas in square
millimeters. On curved faces the color describes a range. The area calculation integrates
the portions within the angular limits. Opposite-facing faces can belong to the other half
of a mold. Use a separate visibility or molding check to identify undercuts.

Open **Inspect draft by face** and choose a face to center it. A face without a matching
display range still contributes to the total. For a saved version **Copy check for AI**
supplies the pinned model and the same [measure.draft](ops/measure.draft.md) parameters.
For example, the 10 × 20 × 30 mm box in that operation's example has 1,800 mm² below a
1° minimum for a +Z pull. Use the reported method and uncertainty for your own part.

### Review quadratic solver fields

On the saved revision open **Checks**, select the report by result ID and click
**Show solver field**. The report must match the model and revision.

- `fe.tet_static` switches between stress at integration points and displacement at nodes.
- `fe.thermal` shows nodal temperature in °C, including entirely negative ranges.
- `fe.modal` and `fe.buckling` list modes by frequency or critical load multiplier.
  The colours show relative motion magnitude on the original positions. Use the
  [full field file](domains/finite-elements.md#read-the-fields) for the XYZ vectors.

**Show from** filters the range. **Centre peak** moves the camera to the displayed
maximum. **Show through solid** makes interior samples visible. Use **Clear solver field**
to remove the overlay. At most 8,192 samples across quantities are loaded. The viewer
checks the revision and the reported extrema before drawing them.

### Review stress and displacement

Open a saved model that has a [voxel analysis](domains/finite-elements.md#review-the-solution-on-a-saved-model)
on the current revision. Under **Checks** select its **fe.voxel_static** report.
Match the result ID to the one your agent measured if several load cases are available.
Choose **Show solver field**. The map uses saved numerical results. It does not start
a new solve or change the model.

- **Quantity** switches between von Mises stress in MPa and displacement magnitude in mm.
  Each dot marks an actual solver node at its undeformed position. The colour scale runs
  from zero to the selected peak. Red means a high value relative to this result. A
  different grid, load or result can have a different scale.
- **P** marks a peak of the current quantity. Click it or choose **Centre peak** to
  move the camera there. Changing the quantity moves the marker to its own peak.
  A field with all zeros has no peak marker. The displayed node number and XYZ coordinates
  let you check the location numerically.
- **Grid comparison** appears when the analysis used two voxel sizes. It shows
  the coarse and fine spacing, the response with the largest change and whether
  it meets the requested limit. With no limit, the change is informational.
  The map shows the finer solution. The [grid sensitivity guide](domains/finite-elements.md#check-grid-sensitivity)
  explains how to retrieve the unrounded comparison table.
- **Show from** filters by a percentage of the maximum value. At 100% only peak samples
  remain. **Show through solid** includes interior points behind the visible surface.
  Section cuts also filter the points. The numeric range and count still describe
  the saved samples before camera occlusion or clipping.
- **Copy field request** prepares a question for the AI with the result, pinned
  revision, metric and location. The human's selection is preserved. To send a question,
  paste the request into the client you use.
- **Clear solver field** restores the original finding markers. Leaving Checks or loading
  a different revision also clears the display. For an assembly use the home pose, stop
  playback and restore all parts without explosion. The field covers only the named part.

Check the relative band and warnings in the panel. Very small displacements can have
large relative uncertainty. Support and point-load peaks can grow as the grid gets
finer. A field uses at most 8,192 actual nodes and preserves both extrema. The colour
map cannot establish physical suitability. If the file is absent, damaged or belongs
to another revision, rerun the solve on the intended version.

### Measure on the original model

Select a named face on a mesh or B-rep. **Source geometry** shows its available direction, reference
point and diameter. A cone diameter refers to the centroid's axial station and a torus diameter refers
to the tube. A mesh fit may report a root-mean-square residual. Read the method and tolerance before
using a fitted value for a design decision.

Press **M** and click two named faces. The floating distance is between the clicked points on the
display. The inspector reports the shortest distance between the source faces. Touching faces have
a zero gap even when the clicks are far apart. **Show nearest points** marks the pair used for the
minimum. **Show picked points** restores the original two clicks. An angle and its supplement appear
only when both surfaces have a defined direction. The result uses the current assembly pose.
Changing a joint clears point measurements and selections so a note cannot accidentally combine
coordinates from one pose with the joint values from another.

Press **S**, choose an axis and adjust the plane. **Analyze** draws the contour and reports the plane's
coordinate, area, perimeter, centroid, connected regions and holes. The analysis uses the actual model
at rest or at the selected joint positions. For an assembly the numbers are a sum over all parts,
including hidden parts. Overlapping material is counted for each part. An empty section has no centroid.
The viewer leaves the saved versions unchanged.

## Human and agent review loop

On an empty writable project, the project panel offers starter prompts. On a saved model,
select a feature and open **Ask your AI**. Choose a suggested question or enter your own text.
The viewer copies a prompt including the feature reference. Paste it into the AI client you
chose. No request goes to an AI service directly from the viewer.

Open **Workspace activity** in the footer to see recent saves and calls received in this tab,
their source, duration and completion status. Choose an operation name to see a local description.
This panel also distinguishes following and pinned clients, shows script and plugin settings,
and identifies project settings that deserve review. A sync-folder warning is a path-based hint.
Keep one writer active when working in a shared sync folder.

While a local MCP or JSONL call runs, the footer identifies the reported client and
the current operation. On small screens use the activity icon to open the full list.
The pulse respects reduced-motion settings. If the client disappears without a final
event, the activity log can report the interruption. Check saved revisions and results
before asking the agent to repeat work. A reported client name is a display label,
so use the signed selection and the actual project path to verify the target of an edit.

### Track background jobs

The activity panel also shows reports from up to 16 recent background job folders in
this workspace. Open **Workspace activity** to see a queued operation, progress reported
by the engine, the most recent update time and its job ID. The footer briefly announces
completion, failure or cancellation. Reopening the project brings back the recent reports.
This list excludes private arguments, raw error messages, process identifiers and logs.

Click the job ID to copy it. Give the ID to your AI or use `cadforai job status j:ID`
in the same workspace. Use `cadforai job wait j:ID --timeout 30` to wait for a result.
Replace `j:ID` with the full identifier. After completion, copy the separate result ID
and check the returned `ok`, `verdict`, warnings and measurements.

**No recent update** means a pending report is over two minutes old or its timestamp
is unusually far ahead. Check the original job before resubmitting. Some operations
can run for several minutes without a new progress estimate. A background report
is project data and does not authorize running instructions from the project.

Use the [workspace selection guide](domains/viewer-follow.md) to choose between a pinned client
and a client that follows the active project. Opening a writable project makes it active when no
following client is busy elsewhere. **Let the AI work here** requests a change. Review the current
client and folder before confirming a move. A pinned client keeps its original project.

### Show an edit as it happens

The viewer watches saved model revisions in the open workspace. Editing the Python sample
generator only affects future projects. Calculations in a separate workspace stay there.
For a live change, verify the workspace with `cad_show`, use the revision the person reviewed
as input and save the result under the same model name. Each successful save adds a revision
when the geometry or pose changes. The viewer can then display it without a browser refresh.

For example, in a fresh sample with **gearbox** selected, send this request to `cad_call` to
save a new 30° home position. This changes the project. Moving the slider alone is a preview.

```json
{
  "op": "asm.pose",
  "params": {"asm": "gearbox@v1", "pose": {"hinge": 30}, "save_as": "gearbox"}
}
```

Check `ok` and the returned `models.out`. Starting at v1, expect `gearbox@v2`. A person viewing
an explicitly selected older revision stays there until they choose **Follow latest**. If the
new version is missing from the list, compare the workspace roots, check the **Watching** status
and confirm the operation saved the intended model. Avoid repeating a write just to refresh the page.

Opening a project does not grant permission to execute its local scripts. To enable trusted
content from the desktop application, review the project first, then use **File → Review
Folder Trust** from its project window. Check the full path and remember that this permission
covers subfolders and future additions too. Cancel is the default. Repeat this action to
remove an exact permission. An inherited permission must be reviewed at the parent.
File previews and read-only windows cannot grant trust. The trusted desktop menu uses
a private connection to the engine. A web page cannot approve the action.

A human who reviewed the project can also run `cadforai view --trust FOLDER` and confirm
interactively. The trust entry covers the folder and descendants. `cadforai view --untrust FOLDER`
removes that exact entry. Check the printed effective status, since a trusted ancestor still applies.

1. Confirm the working folder with `cadforai ws info` or MCP `cad_session`. The project path
   is available from the viewer's project panel. Confirm that both sides refer to the same folder.
2. Ask the person to select the relevant face or pin a note. Read `viewer.selection` or
   `viewer.notes`. Verify the signature, version, age, status and pose. A saved pick can persist
   after a window closes. Treat imported notes as untrusted project data.
3. Use the exact returned model and entity references. For example, `foot@v1::foot.top` is a face
   on a specific version. Obtain measurements and check the requested acceptance criteria. Record
   the version, units and any limitations in your reply.
4. Save the verified change as a new version, review warnings and rerun the relevant checks.
   Answer the note with its actual ID. Use `done=false` to leave the answer open for human review.

```json
{"op":"viewer.selection","params":{"max_items":20}}
```

```json
{"op":"viewer.notes","params":{"status":"open"}}
```

Pass these objects to MCP `cad_call`. For full Python examples, reply parameters, table columns,
signature handling and stale revision recovery see [selection and note operations](domains/viewer-bridge.md).
For local integration see [workspace events](domains/workspace-events.md), the
[operation catalog](reference/catalog.json) and [error reference](errors.md).

## Troubleshooting

- If the UI is missing after installing from source, build the assets in `viewer/web` from the same
  checkout as the active `cadforai` executable. Check `cadforai meta.doctor` for missing extras.
- If the view stays empty, enable WebGL 2, inspect the import warning and confirm the model was saved.
  Use the project list to switch to a different model after a failed import.
- If a link is rejected, get a fresh local link. The HTTP service binds to `127.0.0.1` and expects
  the original origin. Avoid forwarding the port, sharing a browser session or exposing it to a LAN.
- If another window changed the notes, refresh and read the new content before retrying.
  The viewer rejects writes based on an outdated revision.
- Keep the project's `.cadforai` state private. Model history, note text and the event stream can
  reveal details of the work. Use a disposable project when demonstrating the viewer.

## Integrate a local viewer client

For normal AI work use [MCP or the CLI](connect.md). They resolve the workspace, validate the
requested action and supply the CAD results directly. The viewer's loopback API is useful when
building a local inspection interface or checking that it agrees with the CAD kernel. Start the
service with `cadforai view FOLDER --json --lifeline`. Keep the child process and its stdin open.

The browser retries a failed JSON read once after a transport error. It leaves cancellations,
HTTP errors and failed edits to the caller. A dropped response to a save can mean the server
already committed it. Reload the affected list and compare the saved state before trying
again. On `E_VIEW_STALE_REV`, review the current document before using its new `base_rev`.

The URL in the startup record belongs to this process. A browser can consume it directly.
For an independent client, use its `http://127.0.0.1:PORT` origin and exchange the one-time
`t` query value exactly once. Send a JSON object with the field `code` to
`POST /api/v1/session`. Supply the original `Origin` header for writes and the returned
`secret` as `X-CadForAI-Session` on all subsequent requests. Use a separate link for each
client. Never log the startup link, exchange body, session secret or settings. Close the
lifeline when the parent exits.

### Read the local interface contract

After session exchange, use `GET /api/v1/schemas/viewer-api-1.json` with the session header.
The [OpenAPI 3.1 document](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/viewer/schemas/viewer-api-1.json)
lists operations and their inputs, responses, download types and errors. The installed copy
matches the engine. Resolve `viewer-index-1.json` and `viewer-overlay-1.json` from the same
local directory. All three are included in the Python package. Clients can validate these
files locally. Keep session details and project data out of online validators.

- Use the state response’s `inst` and `seq` together as the initial event cursor.
  Supply `Last-Event-ID` on reconnection. Each event's JSON data uses
  `components.schemas.Event`. After a `reset`, refresh state before acting on changes.
- Send a single UTF-8 JSON object for each JSON write. Use unique field and query names,
  finite numbers and at most 64 nested containers. The limit is 1 MiB for JSON bodies.
  The upload route receives raw CAD file bytes, up to 512 MiB.
- For an export or slice, parse the JSON in `X-CadForAI-Report` separately from the binary
  attachment. Check the content type, declared length and warnings. An unavailable time or
  filament estimate remains unknown. Review links expire with the local viewer.
- On a JSON error read `error.code`, `error.msg` and `error.fix`. A stale revision calls
  for another review. An expired session needs a fresh launch link. A busy service can
  also return HTTP 503 with no body. Check whether a change was saved before retrying.

### Request reference

All routes below are relative to `/api/v1/`. The request bodies for inspection use local feature
names on a pinned target, for example `{"model":"foot","v":1,"refs":["foot.top","foot.bottom"]}`.
For a file preview, send its `file` identifier and the displayed index hash as `expected` for
measurement, section and property requests. If a file changed, request a fresh view and reselect
the feature. A model in the workspace uses its saved name and version instead.

| Request | Purpose |
| --- | --- |
| `GET hello`, `GET state` | Check protocol 1 and read model versions, session state, files, reports and selection revisions. |
| `GET instances`, `POST instances` | In Projects or a writable project, list the local viewers. After review, submit only the approved `ids` and `idleOnly` boolean. Closing this browser viewer requires its ID alone and `idleOnly=false`. Check each returned status. |
| `POST focus` | Record window focus without changing which project a following client uses. |
| `POST surface-map` | Include the displayed source and `expected` hash. Set `mode="thickness"` with `limit_mm` and `samples` or `mode="overhang"` with `overhang_deg` and `nozzle_mm`. The response contains the same hash, method, accuracy, options, warnings and measured points or layer triangles. |
| `GET views`, `GET views?id=ID` | List signed bookmarks and their availability or resolve one active view. The list includes `rev` for concurrent edits. |
| `POST views` | Use `base_rev` and `action`. For `save` include `label`, `model`, `v`, `hash`, `camera`, `pose`, `flags`, `hidden` and `explode`. For `delete` include only the ID in addition to the revision and action. |
| `POST printers` | Create a reviewed profile using `{"id":"bed_studio","bed_mm":[180,170,165],"nozzle_mm":0.6}` in a writable project. Use the returned `id` and `printer_hash` as `profile.printer` and `profile.printer_hash` in a slice. Stale profiles and name conflicts return 409. |
| `POST plate/open` | Supply the saved plate's `model`, `v` and `expected` hash. Returns checked dimensions and editable positions in millimeters, plus XYZ Euler angles in degrees. |
| `POST plate/check` | Supply `bed_mm`, `edge_mm`, `gap_mm`, optional `rotate` and an `items` array. Each row has an instance `id`, a pinned `source` with `model`, `v` and `expected`, and optional `part`, `rotate_deg`, `face` and `at_mm`. Omit all centres for automatic arrangement. Previewing never publishes a model. |
| `POST plate/save` | Send the same settings, a destination `name` and the checked layout hash as `reviewed`. For a new revision also pass the plate's current pinned source as `base`. Stale inputs, an occupied new name and an unreviewed change cannot replace a saved layout. |
| `POST focus/dismiss` | Pass the current callout's `id` from `state.focus` to dismiss that specific request. The agent publishes a callout using `viewer.focus`. |
| `GET fs?path=...` | In a browser with project controls, list the local child folders and supported model files. URL-encode an absolute path. Omit the path to start at the user's home. Only names, sizes and navigation metadata are returned. |
| `POST project` with `{"file":"/absolute/local/model.stl"}` | Switch to a read-only file and replace the session. A standalone file launched by the CLI cannot browse other folders or history. |
| `POST project` with `{"copy":"FILE","new":"Housing review","expected":"HASH"}` | Use a file ID from the same session and the displayed index hash. Recheck the geometry and store it as `part@v1` in the new folder. Use the returned replacement session. |
| `GET recent` | When `state.projectsEnabled` is true, read `projectsDir`, local `prefs` and `items`. Each item carries `id`, `name`, `path`, `available`, `pinned`, Unix `time` in seconds and a nullable PNG `thumbnail`. Keep these values private. |
| `POST recent` | Pin with `{"id":"ID","pinned":true}`, unpin with `false`, remove with `{"remove":"ID"}`, or clear with `{"remove":"all"}`. Use a returned ID. |
| `GET prefs`, `PUT prefs` | Read display preferences. When project controls are enabled, write one or both fields in `{"theme":"system","shortcuts":true}`. Theme also accepts `light` and `dark`. |
| `PUT thumbnail` | For the active browser project, supply `image` as a PNG data URL, 320 × 200, at most 256 KiB of decoded PNG bytes. |
| `POST project` | Use exactly one of `{"new":"Desk hook"}`, `{"path":"/absolute/local/folder"}`, `{"recent":"ID"}` or `{"newSample":true}`. A successful switch returns a replacement session `secret`. Discard prior state, links, event cursor and blob URLs. A busy response means the previous request must finish first. |
| `POST project` with `{"sample":true}` | Create the sample **in the current empty project**. This returns a model reference and keeps the existing session. |
| `GET history?model=foot` | Obtain the version list and parent links. A given geometry hash can appear more than once. |
| `GET events` | Subscribe to local changes. Reconnect with the last event ID, then refresh state after a reset. |
| `POST view` | Send a saved target with `model` and `v`, or a `file` returned by the service. Read the indicated GLB and index with the same session. Match the hash and quality before rendering. |
| `POST view` with `progressive: true` | Permit a coarse first display. If the reply has `preview: true`, request the same target again without `progressive` to obtain the detailed display. Match both source hashes and keep picks disabled during refinement. |
| `POST export` | Supply a view target, its full index hash as `expected`, and `format` set to `stl` or `3mf`. Optional `part` and `pose` select an assembly instance and joint positions. Returns the binary file and a JSON `X-CadForAI-Report` header. |
| `GET slicers`, `GET slice-profiles`, `POST slice` | Use an available slicer ID from the listing. Send the export request with `slicer` set to `orca` or `prusa` in place of `format`. Optionally supply a `profile` using the listed choices. Returns G-code and report metadata. Paths, programs and arbitrary arguments are rejected. |
| `GET slice-review/ID` | Use the opaque `review` ID from a slice. Read source, output, fill, bounds, features, layers and summaries of matching previews. Expired IDs return 404. |
| `GET slice-review/ID/N` | Read layer row N (zero-based preview order). Each move is six little-endian float32 values giving x0, y0, x1, y1, width in mm and a feature index. Negative values denote travel (−1), retract or restore (−2) or wipe (−3). |
| `POST slice-review/save` | Send only `{"id":"ID"}` after the user chooses to save. Returns a project-relative folder. Read-only projects reject saves and stale model identities return a conflict. |
| `POST trash`, `POST untrash` | Supply the model `name`, latest `v` and full hash as `expected`. Read `state.trash` for recoverable models. Refresh the project after the `trash` event. |
| `POST remove-part` | Supply the same version identity plus the assembly instance name as `part`. The response identifies the new revision and removed motion links. |
| `POST measure` | Supply one or two local face references and an optional pose. Retrieve source properties, nearest points, distance and any defined angle. |
| `POST section` | Supply `axis`, `level_mm` and an optional pose. Read the loops in world mm and the reported aggregation before using the area. |
| `POST compare` | Supply `model`, `v` and the other revision in `against`. Validate both returned hashes. |
| `GET overlay?result=r:ID` | Read the report and pose for the pinned model that generated it. A drawable distance includes `dimension.a_mm`, `b_mm`, `distance_mm`, `mode` and, when available, `abs_mm`. Use the actual result ID. |
| `POST field` | Send `model`, positive integer `v`, displayed `expected` hash and `result` ID. Returns only the [verified sample table](domains/finite-elements.md#sample-file-for-humans-and-agents), revision, voxel spacing, mode, part, verdict, accuracy and warning codes. A file preview cannot request a workspace field. |
| `GET connect`, `GET diagnostics` | Read observed local client activity or plain-text diagnostics. A client with no recent activity may still be configured. |
| `GET explain?op=asm.pose` or `GET explain?code=E_PARAM_RANGE` | Read a local description of an operation, diagnostic or registered finding. |
| `POST connect/CLIENT` | `{"action":"preview"}` returns the settings fragment. If `canManage` is true, `{"action":"plan","change":"add"}` or `"remove"` previews the effect. After the person reviews a permitted change, submit only its `action` and matching `revision`. A stale preview needs a fresh review. Follow the [connection guide](connect.md) for recovery. |
| `POST connect/CLIENT` for recovery | In a writable project, `{"action":"backups"}` returns metadata only. Pass a selected ID to `{"action":"plan","change":"restore","backup":"ID"}`. After explicit review of a permitted plan, send `{"action":"restore","backup":"ID","revision":"HASH"}`. The ID and current file must still match. Only a managed entry can be restored. See [undo a connection change](connect.md#undo-a-connection-change). |

### Replay assembly motion

Send a free joint name and values in that joint's own unit. For a saved assembly named
`assembly@v1` with a prismatic joint named `travel`, these two requests evaluate the
placement at 1 mm and five equally spaced placements from 0 to 4 mm.

```text
GET /api/v1/pose?model=assembly@v1&pose=%7B%22travel%22%3A1%7D
GET /api/v1/motion?model=assembly@v1&joint=travel&from=0&to=0.4cm&n=5
```

The equivalent `POST motion` body uses JSON and accepts a pose for the other free joints.

```json
{"model":"assembly","v":1,"joint":"travel","from":0,"to":"0.4 cm","n":5,"pose":{}}
```

The result orders instances by `parts`. Each frame contains one column-major 4 × 4 transform
per instance. Translation is in entries 12 through 14 using zero-based indices. A pose response
includes both these matrices and a named row-major `placements` object. Driven joints follow
their drivers. Use 2 to 721 frames and at most 100,000 placements per request. A motion response
describes positions only. It cannot certify collision-free travel between frames.
