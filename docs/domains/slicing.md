---
package: WP-slice
tier: P1
---
# Slicing: OrcaSlicer and PrusaSlicer from the command line, guarded and compared

Slice with a real slicer and get numbers back: layers, time, filament, the toolpath for the as-printed twin and a
comparison with the last slice. The slicer runs from an argument list in private work and data folders: your
slicer settings are never touched.

## Ops

```
slice.detect(slicer=auto) -> slicers (table name path version capabilities)
slice.config(slicer=orca, printer=printer:fdm_generic_0.4, material=material:pla, process=None, overrides={})
    -> keys config_hash effective_flow_ratio plate_offset_mm sources (table key value source) changed_from_vendor
slice.run(model, slicer=orca, printer=..., material=..., process=None, overrides={}, zones="none", rotate_deg=0,
    at_mm=None, runs=1, slicer_timeout_s=900, compare_to="last", min_fill_ratio=None,
    min_fill_layers=None, require_settings_match=false, support_blockers=None)
    -> time_s filament_g filament_mm3 layers objects placement_offset_mm rotation_deg effective_flow_ratio
       deterministic config_hash slicer_version fill_guard_low_layers compared_to
       fill_layers_compared fill_layers_in_minimum fill_layers_excluded fill_missing_layers fill_min_ratio unprinted_mm3
       settings_match settings_unreported settings_different gcode_sha256
       models.toolpath files.gcode files.project_3mf files.log files.per_layer
```

```
cadforai slice.config process=slicer:orca_fine overrides='{"wall_loops": 3}'     # bash
@'
{"process": "slicer:orca_fine", "overrides": {"wall_loops": 3}}
'@ | cadforai slice.config --json -                                              # PowerShell
cadforai slice.run model=bracket zones=intents runs=2
cadforai show r:ID data.sources                                # all rows
```

Presets: `slicer:orca_base` (vendor root: no skirt or brim), `orca_fine` (0.12 mm layers), `orca_strong` (4 walls),
`prusa_base`. Add `cadforai_profiles/slicer/<id>.json`: `{"slicer": "orca", "inherits": "orca_base", "settings":
{"process": {...}}}` (sections machine, process, filament; PrusaSlicer: printer, print, filament). Percent keys take
text (`"40%"`). Printer and material must be FDM (`process` fdm, `fdm.nozzle_degc`).

## Verify the returned slice

Every slice is compared with the whole model, layer by layer, whatever you request.
Examine `ok` and `verdict` independently.

| Answer | Meaning | What to do |
| --- | --- | --- |
| `pass` | Every layer is there, every outline has its line, and no layer holds less plastic than a right one must. Losses can still go unnoticed, see [Plastic of a layer](#how-it-works). | Check the time, settings and other warnings. |
| `fail`, `SLICE_NOT_PRINTED` | The slicer left out places that are under two lines thick, such as fins, thin letters or pins. `unprinted_mm3` gives their volume. Each finding has the place, the heights and the thickness, in the model's own coordinates or, for several models, on the plate. | Make them two lines thick, or follow the finding's `fix`. The Arachne wall generator prints thinner walls than the classic one. When the hint says that one line fits in, layers were lost: slice again. |
| `warn`, `SLICE_NOT_PRINTED` | Only the end of a tip, a tiny dot, or a strip or spot on a single layer is missing. | Decide whether it matters. |
| `warn`, `GCODE_LOW_FILL` | Lines may be missing here. `z_mm` gives the heights. If so, at least `size` mm³ are missing, and it can be more. Slicers also leave narrow insides empty, and then nothing is wrong. | Slice the same project twice (`runs=2`) or compare it with a good slice (`compare_to`). |
| `warn`, `unprinted_mm3` null | A setting changes the outlines on purpose (`slicing_mode`, `make_overhang_printable`), so they were not compared with the model. | Look at the holes and overhangs in the G-code. |
| `warn`, `GCODE_HIGH_FILL` | Solid layers hold more plastic than fits into them. | Check the flow settings. |
| error `E_SLICE_FILL_GUARD` | A layer, a part or a piece that is wide enough to print is missing, or a layer holds less than nine tenths of the least plastic that a right one holds. The message names the G-code file. | Slice again. If it repeats, look at that place in the model. |

To request a measured fill threshold in the same MCP call, pass the following
in a fresh workspace with a configured local slicer.

```json
{"op":"slice.run","params":{"model":"fixture:cube","slicer":"orca",
 "compare_to":"none","min_fill_ratio":0.95,"min_fill_layers":1}}
```

Requesting a minimum ratio checks the worst layer without exceptions. Requesting a
minimum layer count checks how many such layers contributed. A known zero
count fails a positive minimum. An unavailable ratio gives an incomplete
check unless another check has failed.

| Result | What to report |
| --- | --- |
| `fill_layers_total`, `fill_layers_compared`, `fill_layers_excluded` | Total comparison layers and how many could or could not be compared. |
| `fill_layers_in_minimum`, `fill_min_ratio` | Layers contributing to the minimum and the lowest ratio. Null means no available minimum. |
| `fill_missing_layers`, `fill_layer_reasons` | Missing material and counts by exclusion or exception. Get the table with full detail or `cad_show`. |
| `files.per_layer` | CSV of the underlying layer positions, volume comparison, eligibility and reasons. |
| `gcode_sha256` | Full-detail digest of the exact G-code file including comments. Determinism compares normalized files and can give a different answer. |

`require_settings_match=true` checks the effective configuration against
the G-code's own settings block. A known discrepancy fails. An absent key
or missing block with no proven discrepancy makes the check incomplete.
Inspect `settings_different`, `settings_unreported` and any warnings.
The settings echo covers reported configuration only. Inspect the paths
and confirm the actual printer, material and startup settings before use.
No printer command is sent by this operation.

## Exclude supports in a selected region

Call [print.support_blocker](../ops/print.support_blocker.md) on a pinned solid and a
face or body selector. Each connected group becomes an axis-aligned box. Slicers cut the
model and the blocker at the middle of every layer. The box of a slot, pocket or cross hole
therefore reaches 0.5 mm above its roof, so that the first layer of the roof is blocked as
well. A box is at least 1 mm thick along every axis, as across a flat face. It ends at the
selected faces otherwise. Inspect these boxes for neighbouring geometry, particularly on
curved or angled selections.

Use the returned `models.zone_1` and any other zone references in `slice.run`.
These two MCP calls illustrate the sequence. Replace the sample bracket and zone
references with the actual revisions returned in the project.

```json
{"op":"print.support_blocker","params":{"model":"bracket@v2","region":"pad.start"}}
{"op":"slice.run","params":{"model":"bracket@v2","slicer":"orca","overrides":{"enable_support":"1"},"support_blockers":["bracket-zone_1@v1"]}}
```

The slicer places each blocker with its source. Use one matching solid, separately from
saved plates. A geometry change requires a new blocker. The adapters write the native
[OrcaSlicer blocker](https://github.com/OrcaSlicer/OrcaSlicer/blob/main/src/libslic3r/Model.cpp#L2985)
and [PrusaSlicer blocker](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.4/src/libslic3r/Model.cpp#L1294)
volume types in the project 3MF. PrusaSlicer uses `support_material` to enable global supports.
Compare `gcode.stats` support extrusion with a baseline slice and review unsupported spans.
Blocking supports may leave the part unprintable.

## Prepare a print bed

Use [`print.plate`](../ops/print.plate.md) to create a static assembly in build coordinates.
The source models and their mechanical joints stay unchanged. Choose `print.arrange` to
distribute many separate solids across multiple plates. Use `print.plate` for one editable
layout with explicit coordinates, assembly components, and distance checks between silhouettes.

### Worked MCP example

In a new disposable project, pass this JSON object to `cad_call`. Both pieces are built-in
fixtures. Replace them with pinned project references for a real job.

```json
{
  "op": "print.plate",
  "params": {
    "models": {"left": "fixture:cube", "right": "fixture:box:x_mm=16,y_mm=12,z_mm=6"},
    "placements": {
      "left": {"at_mm": [30, 40]},
      "right": {"at_mm": [61, 52], "rotate_deg": [0, 0, 90]}
    },
    "gap_mm": 5,
    "edge_mm": 2.5,
    "save_as": "tray"
  }
}
```

Check `ok`, `verdict`, `data.ready` and `data.issues`. The two footprints have a minimum
gap of 20 mm. The nearest bed edge is 25 mm away. The second piece measures 12 × 16 × 6 mm
after rotation. The complete layout occupies X 25–67 mm, Y 35–60 mm and Z 0–10 mm.
The same reference can be repeated under different instance names to make copies.

For an assembly, use its pinned name for each instance and choose the source part locally.
For example, set `models={"cover":"gearbox@v1","pin":"gearbox@v1"}` and
`placements={"cover":{"part":"lid"},"pin":{"part":"hinge_pin"}}`. The parts begin in
their local coordinate systems. Joint motion, visibility and exploded display spacing have no
effect. Discover actual component names before using this example on your own assembly.

### Placement rules

- Positions are the centres of the turned XY bounding boxes in millimeters, measured from
  the lower left. Every part drops to Z zero. Set all centres or omit all of them for automatic
  shelf packing. Allow an extra 90° turn with `rotate=true`, or set `false` to preserve yaw.
- `rotate_deg` gives extrinsic X, Y, Z rotations, in that order. For a supporting planar face,
  use `face="box.side[+x]"` on the local part and optionally turn about Z afterwards.
  A recessed or curved face cannot be laid flat by that selector.
- The default printer has a 220 × 220 × 250 mm build volume. Set `printer` to an appropriate
  FDM profile or use a rectangular `bed_mm=[width,depth,height]` for layout checks.
  Slicing a saved plate requires a matching rectangular printable area starting at (0,0).
- Footprints follow the entire projected mesh, including overhangs, voids and separate islands.
  A through hole can accommodate a smaller piece. A box alone cannot establish this.
  Touching or intersecting projections fail the check even with a zero requested gap.
  `min_gap_mm` is null for one part. A negative `min_edge_mm` means material extends off the bed.
  The single-plate editor supports up to 128 instances. Large jobs can use more than one layout.
- A completed check can return `verdict="fail"` and a draft for inspection. Fix the placement
  before exporting. A passing layout checks the model geometry. It cannot certify supports,
  adhesion, nozzle travel, exclusion zones, physical machine offsets or print quality.

### Export, slice and independently verify

Use the returned `models.out` for subsequent operations. Do not silently substitute the latest
version. For the first run in an empty workspace, the pinned name is `tray@v1`.

```json
{"op":"io.write","params":{"model":"tray@v1","path":"out/tray.3mf","sidecar":false}}
{"op":"io.read","params":{"path":"out/tray.3mf","save_as":"reopened"}}
{"op":"slice.run","params":{"model":"tray@v1","slicer":"orca","compare_to":"none"},"wait_s":600}
{"op":"gcode.fill","params":{"model":"tray@v1","toolpath":"<slice.run models.toolpath>"}}
```

Submit each line separately and replace the toolpath placeholder. Reopening the 3MF should
give two build objects totalling 2,152 mm³. STL keeps both bodies but has no unit field.
Use millimeters on reopening. A neutral export preserves geometry and placement. Keep the
original project to edit clearance rules and version history.

For a saved plate, omit `rotate_deg`, `at_mm` and zones in `slice.run`. It rechecks
placements, bed size and any configured brim before slicing. It sends already rotated parts
to the slicer, so the additional slicer rotation is zero. Read `print.plate`'s `placed` table
for the design rotations. Check `gcode.read` bounds against the stated layout and use
`gcode.stats` and `gcode.fill` to report the actual coverage. A test with 0.2 mm layers
gave 50 layers in both OrcaSlicer and PrusaSlicer, with seven layers compared in each.

## Choose a profile in the local viewer

Open **Slice**, choose the whole model or a single assembly part, then select an installed
OrcaSlicer or PrusaSlicer. The viewer uses bundled FDM profiles for a 220 × 220 × 250 mm build
volume and 1.75 mm filament. It starts with a 0.4 mm nozzle, PLA and Standard. You can also
choose a 0.6 mm nozzle and PETG, ABS or ASA. The preview shows the selected first layer,
extruder and bed temperatures. Check these values and the machine startup commands in your
slicer before printing. The viewer does not send files to a printer.

| Preset | Layer height for 0.4 / 0.6 mm nozzles | Walls | Top / bottom layers | Infill |
|---|---|---|---|---|
| Standard | 0.20 / 0.30 mm | 2 | 4 / 4 on 0.4 mm, 3 / 3 on 0.6 mm | 15% grid |
| Fine | 0.12 / 0.18 mm | 2 | 6 / 5 | 15% grid |
| Strong | 0.20 / 0.30 mm | 4 | 6 / 6 | 40% gyroid |

The first layer stays at 0.20 or 0.30 mm respectively. Choose a layer height from the nozzle's
list, a whole percentage of infill and grid, gyroid, cubic or rectilinear. At 100% the viewer
selects rectilinear automatically. At 0% only walls and solid shells are printed, and each layer
is checked against its walls. The viewer withholds the G-code when layers lost plastic or when
places of the model are too thin to print, and says how much is missing. Thicken these places
before trying again. The warning `GCODE_LOW_FILL` means that some lines may be missing: slice
again and compare the time and filament.

Expand **Walls, shells, supports and brim** to select 1–10 walls, 0–20 top and bottom layers,
automatic supports or a 0–15 mm outer brim. All presets start without supports or a brim.
Changing printer or process restores that preset's settings. **Reset preset** discards edits
without changing material. Editing any setting clears the prior download and layer review.
The viewer uses standard installation paths unless you select a portable executable at launch.
Use `slice.config` and `slice.run` for custom profiles, tools or additional native settings.

## Save a project printer for the viewer and MCP

Use **Prepare → New printer** or **Slice → New printer** in a writable project. Enter a
short name such as `studio`, the rectangular width, depth and height in millimeters, and a
0.4 mm or 0.6 mm nozzle. Review the build dimensions, profile ID and filename. **Save printer**
creates `cadforai_profiles/printer/bed_studio.json` in the project. Choosing Cancel leaves
the project unchanged. Existing files are never replaced. Use a new name for a variant.

The profile includes the complete generic process defaults for that nozzle and 1.75 mm
filament. It specifies the machine's usable dimensions, not model-specific acceleration,
purge routines or firmware calibration. The plate origin must be at the lower left and the
entire rectangle must be available. Review startup commands, exclusion zones, offsets,
material temperatures and machine limits separately in the actual slicer before printing.

In the plate editor, choose **Bed printer** and confirm the dimensions. Changing the build
volume preserves exact part locations. Choose **Auto-arrange** if you want to move the parts
to fit. The Slice dialog requires a matching volume for a whole plate. Verify the nozzle,
material and process before clicking **Slice**. The saved geometry remains independent of
the selected printer, so you can switch between compatible printers.

An agent in the same project can pass the ID to each operation. In this example the project
printer has a 180 × 170 × 165 mm bed and 0.6 mm nozzle.

```json
{"op":"print.plate","params":{"models":{"block":"fixture:cube"},"printer":"printer:bed_studio","save_as":"trial"}}
{"op":"slice.config","params":{"printer":"printer:bed_studio","slicer":"orca"}}
{"op":"slice.run","params":{"printer":"printer:bed_studio","model":"trial@v1","slicer":"orca","compare_to":"none"},"wait_s":600}
```

Send one request at a time. Verify the first result before using its actual pinned model name.
The centre is (90, 85) mm. In the tested standard PLA setup the 10 mm cube yielded 33 layers
with both slicers. The configuration hash from the viewer matched the same engine and profile
over the CAD API. Configuration hashes can differ between slicers.

The viewer offers only numeric profiles matching the reviewed format. It reconstructs the
settings from packaged defaults and rejects a changed profile before slicing. Hand-edited
native options, program paths and scripts are outside this workflow. If a printer is missing
or has changed, reopen **Slice**, review the choices, and select the intended profile.

## Launch the viewer with a portable slicer

Use this when **Slice** cannot find a portable OrcaSlicer or PrusaSlicer, or when several
versions are installed. Choose a trusted installation outside the model folder. Check its
source and version first. The viewer validates the path and executable name but cannot
verify the publisher or the other files in the installation.

### Choose in the desktop app

1. Open **File → Projects and Recents → Local slicers**. Choose **OrcaSlicer** or
   **PrusaSlicer** and select its executable using the native file chooser. On Windows,
   choose `prusa-slicer-console.exe` for PrusaSlicer.
2. Read the path and SHA-256. **Test slicer** runs that program with your account
   permissions on a temporary 10 mm cube. The engine reads the version from the
   generated G-code. No physical print is requested.
3. Check the version and any warnings. **Use this slicer** saves the path and its
   fingerprint in the app's local profile. Cancelling either review keeps the old
   selection. Reopen the project window, choose **Slice** and review the result.
4. If the file changes or moves, the desktop viewer disables this choice. Review the
   updated installation again or choose **Forget** to resume standard detection.
   Forgetting a selection keeps the slicer, profiles and generated files on disk.
   A path set by the launching environment takes precedence over the saved selection.

The desktop pairing applies to newly opened desktop project windows. A separate browser,
CLI or MCP server keeps its own launch settings. Neither project content nor a browser
request can choose a local executable.

### Choose when launching from a terminal

In a new PowerShell window, set either or both variables to the absolute paths on your
machine and start the viewer from that window. These assignments last for this shell and
its child processes. They leave system settings and slicer profiles unchanged.

```powershell
$env:CADFORAI_VIEWER_ORCA_EXE = Join-Path $env:ProgramFiles 'OrcaSlicer\orca-slicer.exe'
$env:CADFORAI_VIEWER_PRUSA_EXE = Join-Path $HOME 'Apps\PrusaSlicer\prusa-slicer-console.exe'
cadforai view --sample
```

For an automated local test of an already reviewed installation, supply its independently
verified SHA-256 as `CADFORAI_VIEWER_PRUSA_SHA256` or `CADFORAI_VIEWER_ORCA_SHA256` in
lowercase hexadecimal, along with the matching executable variable. Run
`cadforai view --check-slicer prusa --json` or `cadforai view --check-slicer orca --json`.
The check requires both values and runs the existing `slice.detect` probe outside your
project. Inspect `ok`, `version` and `warnings`. The output excludes the installation path.
Check the source of a program before trusting its hash. A hash protects against changes
after review and cannot identify its publisher.

For the desktop app, fully quit it and launch the updated desktop executable from the same
shell in place of `cadforai view --sample`. The desktop shell and engine must both support
these variables. On Linux and macOS, supply the executable inside the installation. For
example, use `CADFORAI_VIEWER_PRUSA_EXE=/opt/PrusaSlicer/prusa-slicer cadforai view --sample`.

| Platform | `CADFORAI_VIEWER_ORCA_EXE` filename | `CADFORAI_VIEWER_PRUSA_EXE` filename |
|---|---|---|
| Windows | `orca-slicer.exe` | `prusa-slicer-console.exe` |
| Linux and macOS | `orca-slicer`, `OrcaSlicer`, `orca_slicer` | `prusa-slicer-console`, `prusa-slicer`, `PrusaSlicer` |

Supply a single local executable. Use the actual path without links, parent directory
segments, variable placeholders, flags, wrappers or URLs. A missing or invalid override
disables that slicer for the session, even if a standard installation exists. Correct the
path or launch again from a fresh shell to restore default discovery. Check the version
in the slice report. Viewer choices stay separate from CLI and MCP tool configuration.
The browser and project files cannot supply executable paths or extra arguments.

## Hand a viewer slice to another agent

After slicing, **Save G-code** downloads the full preview. For a model in a writable project,
save the review to the project to keep the exact mesh, settings and G-code together. Open
the new `slice-<name>-v<version>-<id>` folder. Check `report.json` for `source` (revision,
hash, selected part and pose where applicable), `output` (slicer, version, `profile`,
`config_hash`, estimates and warnings), `fill` and `sha256` file digests. Verify the digests
before comparing files. The settings ID on screen is a prefix of `output.config_hash`.
Treat `output.profile` as the requested settings. A `W_SLICE_SETTINGS_IGNORED` warning calls
for comparing them with the effective settings in `preview.gcode`.

To recheck the saved output over MCP, send one `cad_call` per line in the project workspace.
Replace `<folder>` with the saved folder name and substitute each successful `models.out`.
Use `source.stl` because it captures the particular geometry and pose that were sliced.

```jsonl
{"op":"io.read","params":{"path":"<folder>/source.stl","units":"mm"}}
{"op":"gcode.read","params":{"path":"<folder>/preview.gcode"}}
{"op":"gcode.stats","params":{"toolpath":"<gcode.read models.out>"}}
{"op":"gcode.fill","params":{"toolpath":"<gcode.read models.out>","model":"<io.read models.out>","min_ratio":0.95}}
```

Report the revision, slicer version, settings ID, warning codes, travel and retractions.
Read `verdict` separately from `ok`. Compare `layers_compared` and `low_layers` against
`layers.csv` if available. Sparse infill and bridges can leave layers unjudged. Check
`layers_in_minimum` even when some layers were compared. A zero value means coverage
is incomplete. The [fill breakdown](gcode-twin.md#verify-the-fill-denominator) explains
each exception and the combined sparse and bridge label. A successful slice alone
does not certify a print.
See the [MCP example](../agent-guide.md#export-stl-slice-and-check-g-code-over-mcp) to export
and slice a new revision.

## How it works

- **Effective config.** Layers, later winning: the vendor preset (root of the `inherits` chain), the printer profile
  (bed size, nozzle, layers, widths, walls, shells, infill; a vendor bed origin is kept), the material, each preset
  above the root with only the keys it changes, `overrides`, the adapter's (no thumbnails). A value's source is the
  layer that last changed it. Flow = filament x process x the last M221 of the start G-code; `plate_offset_mm` =
  lowest corner of the printable area.
- **Placement.** One model: turned by `rotate_deg`, its turned footprint centred on `at_mm` (default: plate centre);
  several: `print.arrange`, one plate; `--orient 0 --arrange 0`. Off the plate: `E_PARAM_RANGE` with a retry.
- **Project 3MF.** Placed meshes, zones as modifier parts (solid: 100 % infill along the load), the version tag and
  the whole configuration.
- **Guards.** Success is judged from files; exit codes from `data/quirks/orca-2.4.json`; a failed run's inputs are
  kept in a zip the message names. Settings the G-code reports missing or changed warn. A toolpath over 1 mm outside
  the placed model, or with layers above it, is `E_TOOL_SUSPECT`; `placement_offset_mm` compares walls with the
  sections inset by half a line.
- **Against the model.** Every layer of the model counts, printed or not, cut where slicers cut it: half a layer below
  its top. Each outline needs a line within half its width plus 0.25 mm; gaps under 0.1 mm have none, because slicers
  close them. Places without a line are joined over the layers. Where the model is wide enough for two lines, the
  slice is refused. Thinner places are reported (`SLICE_NOT_PRINTED`). Left out of the report: tips that end less than
  two layers or a line width early, the last 2 mm of sharp corners, and dots or ends of tips on a single layer or
  smaller than a line width cubed (about 0.1 mm³).
- **Plastic of a layer.** Each connected piece of a layer, such as a part of a plate, needs its walls, solid lines
  near the surfaces of the model and in insides up to `minimum_sparse_infill_area`, and between them the infill that
  the file asks for. That gives the least that a right layer holds. With less than nine tenths of it the call stops. A
  smaller loss only warns, because slicers also leave a narrow inside empty. Not every loss shows. About a quarter of
  a layer's plastic can be missing without a word: half of the infill of a part, every second line, or the inner walls
  along a part of the outline. So can all the infill of a post or a straight wall that fits between two lines, up to
  about 8 mm thick with 15 % infill, and with `infill_combination` that of a single layer. A comparison with a good
  slice (`compare_to`) of the same model, with the same settings and at the same place on the plate, shows such losses,
  also in one part of a plate. `runs=2` shows those that differ from run to run. Gaps narrower than a line may be
  filled or not, so there the other layers of the slice tell what is usual (`fill_guard_low_layers` counts those that
  hold less for a reason). With 0 % or lightning infill, or one rising spiral line, only walls and solid places count.
  Only the outlines count with `top_surface_density=0`, and where the parts of a plate have layers at heights of their
  own (`precise_z_height`).
- **Comparison.** The index `slices` keeps the last slice per model, printer, material and slicer; `gcode.compare`
  runs against it, its checks join the verdict and the summary ends "vs last: travel +50.2 m, 14 seams moved". Layers
  that the last slice had and this one lacks fail, unless the model got lower. So do unchanged layers that lost walls,
  solid lines, bridges or infill ("6 layers short of plastic"; `gcode.compare` with the two toolpaths says where).
  Changed or added layers warn, and so does a change of walls or infill in the settings, which the summary names.
  G-code does not name zones, so a slice with other `zones` can also read as short of plastic. `compare_to="none"`
  skips it; a result id (checked before slicing) picks another slice.

## Known slicer quirks (data, each with a regression case)

| Quirk | Guard | Case |
|---|---|---|
| gui_silent: `--help` prints nothing | version from a probe slice | R-slice-0001 |
| 3mf_version_tag: exit -24 without the tag (no project settings: crash) | slice.run writes both | R-slice-0002 |
| narrow_solid_dropout: narrow solid infill dropped | fill guard, comparison | R-slice-0003 |
| vendor_plate_offset: hidden X offset | plate_offset_mm, placement_offset_mm | R-slice-0004 |
| flow_stacking: multipliers multiply | effective_flow_ratio | R-slice-0005 |
| auto_rotate: parts turned by 90 deg | `--orient 0`, bounds check | R-slice-0006 |
| no_thumbnails_headless: no OpenGL | thumbnails empty, no 3MF export | R-slice-0007 |

## Setup and limits

- Lookup: `tools.<slicer>.exe` in `cadforai.json` (`auto`: PATH, then install folders); `tools.<slicer>.args`
  precede the slicer's own (a flatpak wrapper).
- Viewer profiles were exercised with OrcaSlicer 2.4.2 and PrusaSlicer 2.9.8 on Windows.
  PrusaSlicer uses `prusa-slicer-console` and may report `W_SLICER_UNTESTED` for versions outside
  the adapter's tested range. A plugin can add other slicers with `register_slicer`.
- Local tests used the generic 0.4 and 0.6 mm profiles on a plate with an 18 mm bridge
  and a separate model with a narrow cylindrical section. The bridge tests verified the
  XY bounds and solid volume, distinguished bridge and sparse layers and caught one
  deliberately omitted solid layer in each toolpath. With a solid modifier, the minimum
  measured coverage in the cylindrical section exceeded 90% in all four combinations.
  Run `python -m pytest -m slicer tests/integration/test_slice_profiles.py` with both
  slicers available to repeat these software checks. Hardware and material behavior
  still require a physical print.
- Time is the slicer's estimate, filament and layers the toolpath's; `placement_offset_mm` +- 0.1 mm. Never
  cached. `slicer_timeout_s` limits each run. One plate per call.
