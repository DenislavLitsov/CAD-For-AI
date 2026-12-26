# Error and warning reference

Read `error.fix` in the actual result for a correction specific to that call. Exit 1 means a failed or incomplete check. Warnings have exit 0 unless another condition changes the exit code.

| Code | Exit | Meaning | Recovery |
| --- | --- | --- | --- |
| `E_CANCELLED` | 6 | the call was cancelled | run the call again |
| `E_CONVERT_TOL` | 3 | conversion missed its tolerance | loosen tol_mm or simplify the model |
| `E_DEP_MISSING` | 4 | an optional dependency is missing | install the extra named in msg |
| `E_EXPR_INVALID` | 2 | invalid expression | use arithmetic, comparisons, and/or/not, in, abs min max len round sum sqrt sin cos tan, and call names |
| `E_FE_DISCONNECTED` | 3 | the voxel model's bodies do not match the fixtures: a body can move freely, or bodies a voxel apart fused | hold every body with a fixture (print-in-place parts are separate bodies), or join the bodies |
| `E_FE_EQUILIBRIUM` | 3 | the relative force or moment imbalance exceeds 1e-6 | report it with the model; try another voxel_mm |
| `E_FE_NOT_CONVERGED` | 3 | the conjugate-gradient solve did not reach its tolerance within its iteration cap | use a coarser voxel_mm (fewer DOFs converge faster), or check that the fixtures hold every body |
| `E_FILE_APART` | 2 | inside a check, own code looked for a file where it does not lie in this run, or was to delete an export | open the path that the export returns (files.out, $<step>.files.out), or ask ctx.workspace.path_in after it |
| `E_GCODE_PARSE` | 3 | a G-code line could not be read (bad number, arc without centre, binary file) | check the G-code line named in the message (an FDM G-code from a slicer) |
| `E_GEOM_BODIES` | 3 | unexpected body count | check that the operands touch or overlap as intended |
| `E_GEOM_EMPTY` | 3 | empty result | check outline orientation, operand overlap and cutter size |
| `E_GEOM_OP_FAILED` | 3 | kernel op failed | see msg; try the retry patch, smaller radii or other edges |
| `E_INTERNAL` | 10 | unexpected exception (a bug) | report it with the log file named in log |
| `E_KERNEL_MISMATCH` | 3 | the op does not accept this model kind | convert it with model.convert |
| `E_MODEL_INVALID` | 3 | invalid model for this op | repair it with mesh.repair or read it as a surface |
| `E_MODEL_LOAD` | 3 | model cannot be loaded | check the path and format, or read it with io.read |
| `E_NOT_IMPLEMENTED` | 7 | a reserved contract | cadforai plugin new x.<you> --implements <op> |
| `E_OP_CONFLICT` | 4 | several providers of one interface | pick one provider in config providers |
| `E_OP_UNKNOWN` | 2 | no op has this name | find the op with: cadforai ops <task words> |
| `E_OP_VERSION` | 2 | op version not found | drop @<major> or use a version shown by cadforai describe |
| `E_PARAM_CONFLICT` | 2 | mutually exclusive parameters | pass only one of the parameters named |
| `E_PARAM_MISSING` | 2 | a required parameter is missing | pass the parameter named in param |
| `E_PARAM_RANGE` | 2 | parameter value out of range | pass a value within allowed |
| `E_PARAM_TYPE` | 2 | wrong parameter type | pass a value of the type shown by cadforai describe <op> |
| `E_PARAM_UNKNOWN` | 2 | unknown parameter | use the parameter names shown by cadforai describe <op> |
| `E_PATH_OUTSIDE` | 2 | path outside the workspace | use a path inside the workspace or add settings.allow_roots |
| `E_PIPELINE_CYCLE` | 2 | pipeline steps form a cycle | remove one of the dependencies listed |
| `E_PIPELINE_INVALID` | 2 | invalid pipeline file | fix every listed problem and run again |
| `E_PLUGIN` | 4 | a plugin failed to load | read the log; run cadforai plugin test on the plugin |
| `E_PLUGIN_INCOMPATIBLE` | 4 | plugin declares another API | upgrade the plugin or cad-for-ai |
| `E_PROFILE_INVALID` | 2 | invalid profile | fix the listed keys of the profile file |
| `E_PROFILE_NOT_FOUND` | 2 | no such profile | list profiles with: cadforai profile ls <kind> |
| `E_REF_AMBIGUOUS` | 3 | selector is ambiguous | add a filter such as near= or use a candidate name |
| `E_REF_NOT_FOUND` | 3 | nothing matches | use a near miss listed, or list names with model.faces |
| `E_REF_STALE` | 3 | raw index of another version | use a stable name or tag instead of a raw index |
| `E_REF_SYNTAX` | 2 | reference does not parse | fix the reference at the reported column (models: name, name@v2, parts/x.stl, fixture:box:x_mm=10,y_mm=5, r:<id>; entities: model::faces(type=cyl)); quote selectors in YAML and shells |
| `E_SCAFFOLD_EXISTS` | 2 | the scaffold would overwrite existing files | pass --force to overwrite, or choose another plugin name |
| `E_SCHEMA_INVALID` | 2 | file does not match its schema | fix the listed problems of the file |
| `E_SCRIPTS_DISABLED` | 4 | design scripts disabled | set allow_scripts or start with --allow-scripts |
| `E_SKETCH_CONFLICT` | 3 | the sketch's constraints contradict each other (residual above 1e-6 mm after solving) | remove or change one of the constraints the message names |
| `E_SKETCH_UNDER` | 3 | the sketch is under-constrained and require=well was asked | add dimensions or fixes on the entities listed in free, or pass require=any |
| `E_SLICE_FILL_GUARD` | 5 | the G-code lacks a layer, a part or a piece of the model that is wide enough to print, or a layer holds less than nine tenths of the least plastic that its walls, solid places and infill need | slice again (runs can drop narrow infill); if it repeats, check the named G-code with gcode.fill |
| `E_SLICE_NONDETERMINISTIC` | 5 | repeated slices of identical inputs gave different G-code (slice.run reports deterministic=false with a failing check slice.deterministic; callers that need a stable slice raise this code) | slice again later and compare the runs (gcode.compare); a slicer in this state drops infill |
| `E_TIMEOUT` | 6 | the call timed out | raise timeout_s or run it as a job (--job) |
| `E_TOOL_FAILED` | 5 | external program failed | read the tool log named in log |
| `E_TOOL_MISSING` | 4 | external program not found | install the program or set tools.<name>.exe |
| `E_TOOL_NO_OUTPUT` | 5 | external program wrote no output | read the tool log; check the inputs |
| `E_TOOL_SUSPECT` | 5 | external program output failed a guard | read msg and the tool log |
| `E_TOO_LARGE` | 6 | input over a size limit | reduce the input or raise the limit named in msg |
| `E_TWIN_REGISTRATION` | 3 | the toolpath's outer walls do not fit the model within 0.05 mm after registration | check that the toolpath was sliced from this model (same version; pass the model as sliced) |
| `E_UNITS_AMBIGUOUS` | 3 | file units cannot be determined | pass units= explicitly |
| `E_UNIT_DIMENSION` | 2 | wrong unit dimension | use a unit of the dimension the name suffix states |
| `E_UNIT_UNKNOWN` | 2 | unknown unit string | use a unit string listed by meta.units |
| `E_VIEW_AI_BUSY` | 3 | a following AI is working elsewhere | confirm the new folder in the viewer |
| `E_VIEW_CLOSED` | 3 | viewer process closed | reopen the project |
| `E_VIEW_CONFIRM` | 2 | viewer action needs confirmation | confirm in an interactive terminal |
| `E_VIEW_EXPORT` | 3 | display export failed | check the model with measure.summary |
| `E_VIEW_HOST` | 2 | invalid viewer host | open the original loopback link |
| `E_VIEW_INPUT` | 2 | invalid viewer request | check the model and revision |
| `E_VIEW_LOOK_ONLY` | 3 | read-only viewer | open a writable project |
| `E_VIEW_METHOD` | 2 | unsupported viewer request | check the HTTP method |
| `E_VIEW_ORIGIN` | 2 | cross-origin viewer request refused | use the local viewer |
| `E_VIEW_SESSION` | 2 | viewer link expired or invalid | obtain a fresh local link |
| `E_VIEW_STALE_REV` | 3 | the viewer document changed concurrently | reload and retry the edit |
| `E_VIEW_UI` | 4 | missing viewer UI | build the local viewer assets |
| `E_VIEW_UNVERIFIED` | 3 | unverified annotation | ask the user to confirm the note in the viewer |
| `E_VIEW_WORKER` | 3 | geometry worker stopped or timed out | retry with a smaller model |
| `E_WS_GONE` | 2 | the workspace moved or was deleted | ask the user to open the project again in the CAD_For_AI viewer |
| `E_WS_NOT_NAMED` | 2 | ws.gc deletes only in a folder that somebody named | name the folder (--ws DIR, cad_session or cad.session) and repeat the call |
| `W_ALIGN_LIFTED` | 0 | model.align to=bed: part of the model lay below the chosen face, so the model was lifted onto the bed | pick a face on the outside of the part (its convex hull) to rest it on the bed |
| `W_ATTRIBUTES_LOST` | 0 | UVs, colours or materials dropped | avoid the voxel repair fallback |
| `W_AUTO_TESSELLATED` | 0 | a B-rep was tessellated | pass a mesh, or accept accuracy.abs_mm |
| `W_BODIES_CHANGED` | 0 | body count changed | check that the result has the intended bodies |
| `W_BODIES_FAULTY` | 0 | bodies are inside out, there twice, overlap or lie in each other | compare the bodies named in msg with the source of the file, or export it again |
| `W_BREP_REORIENTED` | 0 | an inside-out B-rep solid (faces pointing inwards) was turned outward (BrepModel.outward) | check the source of the shape; the geometry is unchanged |
| `W_CACHED_NONDETERMINISTIC` | 0 | cached result of a nondeterministic op | pass cache=false for a fresh run |
| `W_CASE_FILES` | 0 | a project keeps regression cases in a JSON and in a YAML file | move all cases into one file and delete the other |
| `W_CASE_PINNED` | 0 | a regression case checks an old version of a model, not the newest one | write the model without @vN in the case, its recipe or its script, or add pinned: true to the case when it is meant |
| `W_CHECK_DEFAULT_PRINTER` | 0 | the configured default printer is for another process; the op used its own default printer profile | pass printer= explicitly (a profile of the op's process) |
| `W_CHECK_NO_FEATURES` | 0 | measure.features is not available: deep_holes and nonstandard_drills are null | install the package that provides measure.features, or check holes by hand |
| `W_CROSSCHECK_MISMATCH` | 0 | B-rep and mesh results disagree | inspect the model; report it if it is valid |
| `W_DEPRECATED` | 0 | deprecated op or parameter | use the replacement named in msg |
| `W_DEVIATION_UNSIGNED` | 0 | both are point clouds and a has no normals: deviations are unsigned | give a a surface or normals (a mesh, B-rep or a scan with normals) |
| `W_ESTIMATE` | 0 | the value is an estimate | use a more exact method when one exists |
| `W_FE_LARGE_DISPLACEMENT` | 0 | the part moves more than 5 % of its size: the linear (small displacement) result is not valid | treat the deflection as qualitative: stiffen the part or lower the load until it moves under 5 % |
| `W_FILE_SHADOWED` | 0 | a relative name means two files, seen from the project folder and from the current directory | pass the full path of the file you mean |
| `W_FOLDER_ASSUMED` | 0 | no usable folder was named: the viewer's project, a new one or the default is used | name the folder: --ws DIR, workspace=DIR, cad_session or CADFORAI_WORKSPACE |
| `W_FOLDER_CHANGED` | 0 | the user changed the viewer project | re-check model names, refs and note ids in this workspace |
| `W_FOLDER_RESTRICTED` | 0 | an untrusted folder's plugins or settings were ignored | ask the user to press Trust this folder in the CAD_For_AI viewer |
| `W_GCODE_NO_FEATURES` | 0 | the G-code names no features: every extrusion counts as the object; walls, seams and solid layers unknown | slice with feature comments on (;TYPE:, the default of OrcaSlicer, PrusaSlicer and Cura) |
| `W_GCODE_NO_WALLS` | 0 | the toolpath has no outer walls: registration used the first layer only and a wrong model is not caught | read G-code with feature comments (;TYPE:), as slicers write by default |
| `W_GCODE_PLATE_FRAME` | 0 | slices compared on the plate: a print placed elsewhere also shows moved seams and changed layers | compare toolpaths that carry their plate transforms (slice.run records them; gcode.read plate_transform=) |
| `W_INTENT_LOST` | 0 | an intent lost its targets | re-add the intent with model.intent |
| `W_INTENT_PARTIAL` | 0 | new faces match the filter of an intent that stays on the faces it was put on | add an intent for the new faces when they matter as well |
| `W_IO_FORMAT_MISMATCH` | 0 | io.write format= contradicts the file extension | name the file with the extension of its format (io.read picks the format by extension) |
| `W_JOB_NOT_DETACHED` | 0 | job ends with its parent | keep the parent running until the job ends |
| `W_KERNEL_DOWNGRADE` | 0 | a less exact kernel was used | install the B-rep kernel or accept the accuracy |
| `W_LOW_RESOLUTION` | 0 | resolution was coarsened | raise max_tris or simplify the model |
| `W_NAMES_RESET` | 0 | entity names were reset (hull, minkowski) | re-tag the result with model.tag |
| `W_NONDETERMINISTIC` | 0 | repeated runs differ | pin the tool version and settings |
| `W_NONFINITE` | 0 | NaN or infinite values written as null | check the inputs of the metric |
| `W_NOTE_UNVERIFIED` | 0 | unverified selection or notes from a folder | confirm with the user before acting |
| `W_NOT_SOLID` | 0 | not a closed manifold | repair it with mesh.repair |
| `W_NO_INTENTS` | 0 | the model has no intents | add intents with model.intent |
| `W_OUTPUT_UNRESOLVED` | 0 | a pipeline output could not be resolved and is null | fix the $ reference of the output named in msg |
| `W_PART_COINCIDENT` | 0 | pattern copies or hole positions fall on each other and count once in the geometry | check the pattern centre and step, or remove repeated positions |
| `W_PART_EDGES_SKIPPED` | 0 | selected seam or free edges were skipped: they join no two faces | select edges between two faces (no seams, no free edges) |
| `W_PART_HOLE_BREAKOUT` | 0 | a hole crosses the boundary of its face, so it cuts a notch | move the hole away from the face boundary, or drill a smaller diameter |
| `W_PART_NO_EFFECT` | 0 | a union or cut left the volume unchanged: the tool misses the model or lies inside it | move the tool so that it overlaps the model (check its position and the op) |
| `W_PART_PROFILE_OFF_PATH` | 0 | the sweep profile lies far from the path's start, so the solid does not follow the path | draw the profile at the path's start, across the path |
| `W_PLUGIN_SHADOWED` | 0 | plugin op shadows a built-in | rename the plugin op to x.<plugin>.<op> |
| `W_PRINT_LOOSE_BODIES` | 0 | print.split_for_bed: a part consists of several separate bodies | print and join each body on its own, or turn the model so that the cuts fall elsewhere |
| `W_PRINT_NO_DOWEL` | 0 | print.split_for_bed: a glue joint has no room for a dowel | use a smaller dowel_mm, or align the parts there by hand |
| `W_PRINT_NO_ZONES` | 0 | print.zones found nothing to make a zone of | add a solid_zone intent (model.intent kind=solid_zone), or pass source=tags with tags, or source=auto |
| `W_PRINT_ONE_DOWEL` | 0 | print.split_for_bed: a glue joint has room for one dowel only, so it can turn about it | use a smaller dowel_mm, or hold the parts straight while the glue sets |
| `W_PRINT_PIP_BRIDGE` | 0 | the ring of a print-in-place swivel spans more over the tongue's slot than the gap below it takes | use a smaller stop_deg or a smaller scale, as the warning says |
| `W_PRINT_PIP_FUSE` | 0 | a print-in-place joint's parts lie too close as printed: under two empty layers, or under the printer's gap | use the fit or the stop_deg that the warning names |
| `W_PRINT_PIP_LOOSE` | 0 | a print-in-place joint's parts can slide apart along the axis | put an a knuckle on both sides of a b knuckle (or b on both sides of a) |
| `W_PRINT_PIP_OVERHANG` | 0 | a print-in-place joint leaves a face flatter than 45 deg over an air gap | keep \|stop_deg\| <= 45, or support the stop face |
| `W_PRINT_RELIEF_REDUCED` | 0 | print.relieve_first_layer: walls too thin for the inset keep their full width and their elephant foot | repeat with the smaller inset_mm on the part before the relief (the message names both), or trim it by hand |
| `W_REF_UNSTABLE` | 0 | resolved by fingerprint or raw index | use stable names or tags |
| `W_RUNS_ERRORED` | 0 | pipeline runs of a sweep or search errored; their values are unknown | read msg: fix the step named there, or narrow the range or grid |
| `W_SCAN_MISMATCH` | 0 | the scan does not fit the model in this place: far smaller, too far off, or better when turned or mirrored | follow the message: check unit, side and version of the scan, or turn it as given and pass init=none |
| `W_SKETCH_POLYLINE` | 0 | the result lost its true arcs: polylines at tess_tol_mm | offset by less, or simplify the outline, to keep exact arcs |
| `W_SLICER_PROBE` | 0 | the version probe slice of an installed slicer failed; its version is unknown | run slice.run once to see the slicer's own error, or check tools.<slicer>.exe in cadforai.json |
| `W_SLICER_UNTESTED` | 0 | the installed slicer version is not among the versions its quirks file was tested with | slice anyway and check the result (gcode.compare, gcode.twin), or install a tested version |
| `W_SLICE_BASELINE_LOST` | 0 | the last slice in the workspace's slices index no longer loads (removed by ws.gc?); not compared | slice again to start a new baseline, or pass compare_to=<result id> of a kept slice |
| `W_SLICE_SETTINGS_IGNORED` | 0 | settings passed to the slicer are missing from, or differ in, the configuration its G-code reports | check the key names and values in the G-code's config block (percent keys take text such as '40%') |
| `W_SLIVERS_REMOVED` | 0 | tiny bodies removed | check operands for coincident faces |
| `W_TAG_LOST` | 0 | a tag no longer resolves | re-create the tag with model.tag |
| `W_UNITS_ASSUMED` | 0 | unitless file read as mm | pass units= when reading the file |
| `W_VERSION_RACE` | 0 | the model name moved meanwhile, or an older version was named: later changes are not in the result | compare the versions named in msg; a retry patch pins the version that was read |
| `W_VIEWER_CLOSED` | 0 | nobody named a folder and the viewer is closed: its last project is used | ask the user to open the viewer to watch, or name another folder |
| `W_VIEWER_ELSEWHERE` | 0 | the viewer shows another workspace | check the current folder with the user |
| `W_VIEW_EMPTY` | 0 | the model has geometry but the picture shows no cell of it | pick another view or section_mm, or check the model with measure.summary |

## Finding codes

| Code | Unit | Meaning |
| --- | --- | --- |
| `CAM_UNCUT` | mm2 | a place too narrow for the cutter, beyond the inner corners it rounds |
| `CASTING_HOT_SPOT` | mm | radius of a local inscribed sphere above the screening threshold |
| `CASTING_UNDERCUT` | mm2 | surface the pattern cannot release along the pull (needs a core) |
| `CASTING_WALL` | mm | wall shortfall for the selected casting process |
| `CNC5_ACCESS` | mm2 | surface beyond all tested spindle directions |
| `CNC_DEEP_HOLE` | ratio | a hole deeper than 10 x its diameter (size: depth / d) |
| `CNC_DEEP_POCKET` | ratio | a pocket deeper than max_depth_width_ratio x its width |
| `CNC_DRILL_REACH` | mm | hole depth beyond every matching drill's flute length |
| `CNC_DRILL_SIZE` | mm | a hole of no standard or listed drill size (size: its diameter) |
| `CNC_DRILL_UNLISTED` | count | required drill size is missing from the selected tools |
| `CNC_INACCESSIBLE` | mm2 | surface no setup's tool reaches (undercut, or hidden under one) |
| `CNC_INNER_RADIUS` | mm2 | material a tool of the corner limit leaves in a corner (per section) |
| `CNC_THIN_WALL` | mm | a wall thinner than the machine's min_wall_mm (size: the shortfall) |
| `CNC_TRAVEL` | mm | a requested setup exceeds the machine travel in its reference frame |
| `DMLS_BED_FIT` | mm | build volume exceeded |
| `DMLS_DOWN_SKIN` | mm2 | down-facing area beyond the angular limit without nearby support |
| `DMLS_ESCAPE_COUNT` | count | missing usable openings in a powder cavity with an exit |
| `DMLS_ESCAPE_SMALL` | count | an escape hole under min_escape_hole_mm (value: its width) |
| `DMLS_TRAPPED` | mm3 | metal powder in a void without an escape hole of min_escape_hole_mm |
| `DMLS_WALL` | mm | wall shortfall for metal powder-bed fusion |
| `FDM_BED_FIT` | mm | the model does not fit the build volume (size: the overshoot) |
| `FDM_BELOW_BED` | mm | with place=false, geometry below the bed plane z = 0 |
| `FDM_BRIDGE` | mm | a bridge longer than bridge_max_mm |
| `FDM_FIRST_LAYER_GAP` | mm | first-layer pieces closer than elephant foot + one line |
| `FDM_GAP_FUSE` | mm | bodies closer in a layer than the printer's pip_radial_mm (they fuse) |
| `FDM_ISLAND` | mm2 | a region that starts in mid-air (under island_share_ratio supported) |
| `FDM_NO_LAYER` | mm | a body no layer's mid-plane cuts: nothing prints (size: its height) |
| `FDM_OFF_BED` | mm | a body that does not touch the bed (size: its height above it) |
| `FDM_OVERHANG` | mm2 | projected area of surfaces steeper than overhang_deg |
| `FDM_SPARSE_CORE` | mm2 | a neck whose core prints sparse (size: core; value: predicted fill) |
| `FDM_THIN_1LINE` | mm2 | a region narrower than one line width: it does not print |
| `FDM_THIN_2LINES` | mm2 | a region narrower than two line widths: fragile |
| `FDM_Z_GAP` | count | fewer empty layers than z_gap_layers between two bodies |
| `FE_HOTSPOT` | ratio | a local maximum of the utilisation (size); value and limit: its stress in MPa |
| `GCODE_BARE_SPOT` | mm | a spot of a zone wider than a line width with no bead |
| `GCODE_BODIES_TOUCH` | mm | two bodies touch or overlap in the model itself, so they print as one part: right for a part drawn as several shells, wrong for parts that should move |
| `GCODE_FUSED` | mm | beads of two parts touch or overlap: the parts print fused (size: the shortfall to min_gap_mm) |
| `GCODE_GAP_NARROW` | mm | beads of two parts closer than min_gap_mm (size: the shortfall) |
| `GCODE_HIGH_FILL` | ratio | a judged layer extrudes over 1.15 x its model section: over-extrusion, or another object on the layer (size: the excess) |
| `GCODE_LAYER_MISSING` | count | layers of the last slice that the new one does not print, or prints without an outer wall (size: layers) |
| `GCODE_LOW_FILL` | ratio | a layer extrudes less than min_ratio of its model section with no geometry reason: dropped lines? (size: the shortfall). In slice.run: lines may be missing at a place (size: the least volume in mm3) |
| `GCODE_SEAM_MOVED` | count | seams that moved more than 1 mm from the last slice |
| `GCODE_SEAM_ON_FACE` | count | layer seams on a face of a no_seam intent |
| `GCODE_SOLID_FILL_SHORT` | mm3 | an unchanged layer holds less plastic than in the last slice (size: the shortfall) |
| `GCODE_UNSUPPORTED` | mm | a stretch of bead laid over nothing (bridge or cantilever) |
| `GCODE_ZONE_ACROSS` | ratio | too little of a zone's bead length runs along the load (size: the shortfall) |
| `GCODE_ZONE_FILL` | ratio | a zone prints less solid than its min_fill_ratio (size: the shortfall) |
| `LASER_BED_FIT` | mm | cut path extents exceed the selected cutting bed |
| `LASER_CROSSING` | count | Separate touching or crossing contours. |
| `LASER_DUPLICATE` | count | Remove repeated segments, including reversed copies. |
| `LASER_OPEN` | count | Close the path at the loose endpoint. |
| `LASER_SMALL_FEATURE` | mm | Widen this outline or select a finer process. |
| `LASER_SMALL_HOLE` | mm | Enlarge the opening or finish it separately. |
| `LASER_STOCK_MARGIN` | mm | the cut envelope with kerf and edge margin exceeds the blank |
| `LASER_THICKNESS` | mm | stock exceeds the selected process thickness limit |
| `LASER_THIN_WEB` | mm | Increase spacing between contours. |
| `LASER_WEB_CONSUMED` | count | the kerf consumes the entire web between paths |
| `LASER_WEB_MARGIN` | mm | the material left between paths is below the requested minimum |
| `MJF_BED_FIT` | mm | build volume exceeded |
| `MJF_CLEARANCE` | mm | shortfall in component separation |
| `MJF_ESCAPE_COUNT` | count | insufficient usable escape holes in a chamber |
| `MJF_ESCAPE_SMALL` | count | escape below the minimum opening width |
| `MJF_THICK_SECTION` | mm | inscribed diameter exceeds specified maximum |
| `MJF_THIN_WALL` | mm | wall below the MJF profile limit |
| `MJF_TRAPPED` | mm3 | powder without an adequate escape path |
| `MOLD_DRAFT` | mm2 | area of a face drafted less than the limit against the pull |
| `MOLD_SHARP_CORNER` | mm | an internal corner of radius under min_corner_r_ratio x wall |
| `MOLD_SIZE` | mm | predicted linear shrinkage exceeds the supplied size tolerance |
| `MOLD_THICK_ZONE` | mm | a section over max_thick_ratio x the nominal wall (sink marks) |
| `MOLD_THIN_WALL` | mm | a wall thinner than the profile's min_wall_mm (size: the shortfall) |
| `MOLD_UNDERCUT` | mm2 | surface neither mould half releases (needs a side action) |
| `SHEET_ALLOWANCE` | mm | bend allowance change beyond the supplied per-bend tolerance |
| `SHEET_BEND_RADIUS` | mm | Increase the inside bend radius. |
| `SHEET_HOLE_BEND` | mm | Move the opening away from the bend tangent. |
| `SHEET_HOLE_EDGE` | mm | Leave more stock between the opening and free edge. |
| `SHEET_RELIEF` | count | a fold ends inside material without an opening |
| `SHEET_SHORT_FLANGE` | mm | Lengthen the straight portion next to the bend. |
| `SHEET_SMALL_HOLE` | mm | Enlarge the hole or drill it after forming. |
| `SHEET_THICKNESS` | mm | difference between actual sheet thickness and selected profile |
| `SKETCH_BRANCH` | count | three or more outline entities meet at one point (ambiguous profile) |
| `SKETCH_KERF_GAP` | mm | two contours closer than the kerf: their tool paths overlap; size = the gap between the contours |
| `SKETCH_KERF_HOLE_LOST` | mm | a hole narrower than the kerf cannot be cut and is left out of the tool path; size = its width |
| `SKETCH_OPEN_END` | mm | an outline chain ends without closing; size = gap to the next open end |
| `SKETCH_SELF_INTERSECTION` | count | two outline entities cross or touch away from a shared end |
| `SLA_BED_FIT` | mm | the model does not fit the build volume (size: the overshoot) |
| `SLA_CUP` | mm3 | a cavity open downward that traps resin and sucks on every peel |
| `SLA_DRAIN_COUNT` | count | missing usable openings in a drainable resin cavity |
| `SLA_DRAIN_SMALL` | count | a drain hole smaller than min_drain_hole_mm (value: its width) |
| `SLA_ISLAND` | mm2 | a layer piece that starts in mid-air (a local minimum): needs a support |
| `SLA_PEEL_AREA` | mm2 | largest sampled layer area exceeds the supplied process limit |
| `SLA_THIN_WALL` | mm | a wall thinner than the printer's min_wall_mm |
| `SLA_TRAPPED` | mm3 | resin in a void without a drain hole of min_drain_hole_mm |
| `SLICE_NOT_PRINTED` | mm3 | a piece of the model that the slicer left out, where the model is under two lines thick (size: its volume) |
| `SLS_BED_FIT` | mm | the model does not fit the build volume (size: the overshoot) |
| `SLS_CLEARANCE` | mm | bodies closer than the printer's min_clearance_mm (they sinter) |
| `SLS_ESCAPE_COUNT` | count | missing usable openings in a powder cavity with an exit |
| `SLS_ESCAPE_SMALL` | count | an escape hole under min_escape_hole_mm (value: its width) |
| `SLS_THICK_SECTION` | mm | sampled inscribed diameter exceeds the requested section limit |
| `SLS_THIN_WALL` | mm | a wall thinner than the printer's min_wall_mm |
| `SLS_TRAPPED` | mm3 | powder in a void without an escape hole of min_escape_hole_mm |
| `SOLID_BREP_INSIDE_OUT` | count | a B-rep solid's faces point inwards (negative volume) |
| `SOLID_BREP_INVALID` | count | BRepCheck_Analyzer reports an invalid B-rep sub-shape |
| `SOLID_BREP_SELF_INTERSECTION` | count | the B-rep intersects itself |
| `SOLID_BREP_SMALL_EDGE` | count | a B-rep edge is shorter than its tolerance |
| `SOLID_DEGENERATE` | count | zero-area triangles (a repeated or collinear vertex) |
| `SOLID_DUPLICATE` | count | triangles repeating the vertices of an earlier triangle |
| `SOLID_FLIPPED` | count | edges whose two triangles disagree on orientation |
| `SOLID_INSIDE_OUT` | count | a closed body whose normals point inward (size: triangles) |
| `SOLID_NONMANIFOLD` | count | edges shared by more than two triangles |
| `SOLID_OPEN_EDGES` | count | edges used by one triangle only: the surface has holes |
| `SOLID_OVERLAP` | mm3 | bodies that overlap, are there twice or lie in one another, cavities through the surface (size: what is shared) |
| `SOLID_SELF_INTERSECTION` | count | pairs of triangles that cross each other |
| `SOLID_SLIVER` | mm2 | a region thinner than 0.01 mm, e.g. the skin of a coplanar cut |
| `THERMOFORM_UNDERCUT` | mm2 | negative draw faces |
| `TURNING_PROFILE` | mm | radial variation around a spindle section |
| `TURNING_UNDERCUT` | mm2 | surface inaccessible from outside along a radial ray |
| `WELD_ACCESS` | count | sampled torch envelope blocked |
| `WELD_GAP` | mm | root gap above the weld limit |
