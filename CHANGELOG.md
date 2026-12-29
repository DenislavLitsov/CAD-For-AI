# Changes

## Unreleased

- Sections in the plane of a face are right on exact parts. Cut at the top of a plate under a boss, at the floor of a
  pocket or a blind hole, at a shaft shoulder or a counterbore, `measure.section` gave too much perimeter, a second
  region and a false hole. `sketch.from_section` and `draw.section` stated the full area, but the outline they saved
  had a hole under the boss and could not be extruded. `check.laser` failed a plate with a pocket of half its depth for
  duplicate lines. The outline is whole now and the inner step leaves no line in it, as on meshes.

- Sections of an exact part with several bodies, as in many STEP files, count every body and every contact once. Two
  equal blocks on top of each other gave twice the area where they touch, a small block on a large one the small
  outline, two that overlap `E_GEOM_EMPTY`, and a bolt that fills its hole became a hole in the plate. Bodies of a mesh
  file that touch count once, too. The rounding of an STL, OBJ or 3MF file left slits between them once they were turned,
  which counted as dozens of holes around a bolt.

- Sections of parts from STEP and IGES files are complete, however the part is turned. The kernel left out pieces or
  everything without a word. In the plane of a face where a round begins, a hole was filled or a boss left out in one
  position out of eight. With few decimals in the file, the answer straight across a round bar was "misses the solid" in
  one position out of five, and of the end of a tube or a plate there could be half. A few thousandths of a millimetre
  below the top of a countersunk plate there was no section, or its hole was filled, and a disc with a rounded groove
  could have more area than without it, because two pieces lay on each other. Now and then that happened to parts
  that never were in a file, as through the axis of a round notch in a wedge (12 instead of 27 mm2). A lost piece is
  noticed now and found in another way. Where that fails, there is `E_GEOM_OP_FAILED` instead of a number, and the
  section of the mesh is the way on.

- A turned part from an STL, PLY or glTF file can be cut in the plane of one of its faces. These files round every
  corner, and the section came out in shreds: 1068 mm2 with 26 holes instead of 2280 mm2 with one. `plane:z=4.1` also
  finds a top that the file holds at 4.0999999 mm. The accuracy states what the rounding may change.

- `sketch.from_section` and `draw.section` state the area of the outline that they save. For curves other than arcs it
  consists of chords, and `accuracy.abs_mm2` states what they may miss. The chords follow every wave of a spline: across a
  rosette with nine waves they had lost 7 % of its area. In a turned part from a STEP file with seven decimals or fewer
  the arcs and lines did not quite meet, and of a plate of 2269 mm2 an outline with 302 mm2 was left. It is closed now.
  An outline that does not hold the section is refused instead of saved, and so is an inside-out solid, whose section was
  the whole plane with a hole.

- A section leaves an exact part as it is. It could widen the tolerances of the part in memory, so that a later
  operation in the same process made a slightly different file. `measure.section` of an exact part cuts once instead of
  twice.

- `mesh.boolean_exact` is right for stepped and tilted parts. It refused clean unions and cuts, or said that two parts
  have nothing in common although they overlap, when faces of one part lie in one plane and look in opposite
  directions. For many tilted parts, and for a round hole in the middle of a square plate, it returned a mesh that
  `check.solid` rejects. Now every result passes `check.solid`, except for slivers where the shape itself is that thin,
  and has about as many triangles as that of `mesh.boolean`. When there is no valid result, the error states the place
  and the exact volume, or names the operand that is broken itself.
  - `mesh.boolean_exact` results changed: `bodies` is new, and the meshes have fewer triangles.

- `mesh.boolean_exact` counts faces as flush that miss each other only by the rounding of their numbers. Blocks that
  touch at x = 3.1 become one body, and so do a box and its lid that were turned, written to 3MF files and read again.
  `accuracy` says how far the volume may be off for it. What the 7 digits of an STL file leave between such faces, films
  of some millionths of a millimetre, is taken out of the result, and `W_SLIVERS_REMOVED` says so.

- `mesh.boolean_exact` takes parts with several bodies that touch or overlap. It counted the volume that overlapping
  bodies have in common twice, and refused bodies that touch, or said that nothing is left. A union joins them now,
  and a cutting tool of several bodies cuts like one. An operand with a body that is inside out is refused by name.

- `mesh.boolean_exact` is right for parts that touch themselves in a point or along a line, such as a block with a
  round void that just reaches a wall. Once such a part was turned, whole regions beside it could count as inside: a
  cube 10 mm away was cut out of the part or vanished in a union, and an intersection reported an overlap. A part
  that crosses itself is named as broken now, also when an intersection finds nothing. Every volume is checked with
  the kernel of `mesh.boolean` before it is returned.

- `mesh.boolean_exact` keeps the materials of both parts. A coloured part lost its colours without a word. A warning
  names what is dropped: texture coordinates, vertex colours, and a material that a union covers completely.

- `check.solid` and `check.fdm` take about 0.15 s less on a part without findings. They look up the names of faces only
  when there is something to name.

- Files with several bodies get the right volume and weight. `io.read`, `io.usd`, `io.ifc`,
  `mesh.repair`, scripts and `cad.save` look at every body of a mesh, by the rule of the 3MF
  specification and of slicers. One that is inside out is turned round, bodies that overlap are
  united, and one that is there twice counts once. The plain sum used to stand in the reply: two
  boxes that overlap by half counted as two whole ones, and a box with its faces inwards was
  subtracted. The new warning `W_BODIES_FAULTY` names these bodies with volume and place. Real
  cavities, separate bodies and bodies that only touch stay as they are. A body with a colour of its
  own in the material of another one, like the letters in a two-colour plate, stays too, and its
  place is cut out of the other one. A file that is inside out as a whole is read now instead of
  refused. With `as_kind=surface` the triangles stay as they are in the file, with the same warning.

- Bodies that touch are read from an STL file as bodies of their own, also along curved faces, such
  as a screw in its nut or two blocks that meet in a relief. Where they share corners, the triangles
  of one could be joined to those of the other. A plate with the pin that fills its hole came back
  as one body or as 13, a screw in its nut as hundreds, and `check.solid` failed them or ran out of
  memory. The number of `bodies` of such files changes.

- `check.solid` judges every body. One that is inside out, there twice, overlaps another or lies in
  its material makes the model invalid, with a finding at its place (`SOLID_INSIDE_OUT`, or
  `SOLID_OVERLAP` with the shared volume). Such models could pass as valid, because only the sum of
  all volumes was looked at. A file given by its name is judged as it is written, not as the solid
  that is read from it, and `measure.summary` calls it invalid, too. `bodies` is the number of
  separate pieces of material. Bodies that only touch no longer fail, and neither does a closed mesh
  with a triangle without area. An exact solid whose faces point inwards, and a closed skin that is
  no solid, are not valid any more.

- Copies that a 3MF plate or a STEP assembly scales, stretches or mirrors have the right volume and
  weight. They counted with the size of the original. Each shape is a part of its own now, named
  `clip_150pct` or `clip_mirrored`. A mirrored part of an assembly is the right way round in the
  files written from it. It was a hole there, or the export was refused.

- Helper bodies of an OrcaSlicer, Bambu Studio or PrusaSlicer project are not read as material any
  more. Modifiers, support blockers and support enforcers are left out, and negative parts are cut
  out of their object. The new `helpers` table of `io.read` and `io.info` names each one with its
  role.

- `io.ifc` reads mirrored copies, blocks, pyramids and bodies with faces turned the wrong way. They
  were left out, or subtracted from the rest of their element: a double door with one mirrored leaf
  had 22 % of its volume.

- `mesh.repair` leaves a closed mesh as it is, but for its faulty bodies. A post that reaches into a
  block was taken for a cavity when one of its corners lay inside. A flat sheet without volume is
  an error now. It used to give a solid of 0 mm3.

- A file that you have exported just before a check stays yours. When the check began within 0.02 s after the export, as
  the next call of a recipe or a script does, a design script or an operation of a plugin could delete the file or move
  it away. It is stopped with `E_FILE_APART` now, as for every other export of yours.

- `slice.run` results changed. Every slice is compared with the whole model, layer by
  layer. Fins, letters and pins thinner than a line, which slicers leave out, give the
  verdict `fail` with their place, thickness and volume (`unprinted_mm3`). Before, the
  answer was `pass` or no verdict. Lost tips, and strips or spots on a single layer, only
  warn. Missing layers at the top and a missing part of a plate stop the call with
  `E_SLICE_FILL_GUARD`. So does a layer with less than nine tenths of the least plastic that
  its walls, solid places and infill take. A smaller or less certain loss gives the new
  warning `GCODE_LOW_FILL` with its place, heights and volume, and the reply keeps its
  files. A complete slice says `pass`, also the first one. The guide names the losses that
  only a comparison with a good slice shows. No longer refused: hollow, lightning and
  spiral prints, thin posts whose small inside gets no line of infill, and layers 2 to 10 %
  below the prediction. Settings that change the outlines on purpose (`slicing_mode`,
  `make_overhang_printable`) give `warn`, because nothing was compared. Too much plastic is
  reported. The slicing report of the viewer lists the codes of these warnings.

- `gcode.compare` results changed. Layers that the new slice lost fail, at the top, at the
  bottom and in between. The answer counts missing, added and compared layers. Before, a
  file cut in half passed. Layers whose outline did not change are compared in their walls,
  solid lines, bridges and infill. Before, only solid infill counted, so a post without
  any of its infill passed. A taller part, another layer height, a hole that got a little
  wider, or a part that changed or moved elsewhere no longer reads as lost infill. When the
  files ask for other walls or infill, the new value `settings_changed` names the settings,
  and less plastic only warns. The verdict is no better than `warn` then, and when only
  some of the layers could be compared.

- `gcode.gaps` and `gcode.twin` results changed. Parts printed directly on each other count
  as fused. Before, only gaps inside a layer were measured. The table `pairs` has a new
  last column `empty_layers`, the layers without plastic between two parts. Bodies that
  touch or overlap in the model itself, such as the shells of a downloaded mesh, give the
  warning `GCODE_BODIES_TOUCH`. Before, shells that overlap sideways failed as fused.
  `gcode.gaps` counts them in the new value `touching_pairs`, not in `fused_pairs`. A joint
  that should move needs 0 in both.

- `gcode.coverage` and `gcode.fill` results changed, like those above, in their findings:
  each names the worst of several places that lie close together. Before, it named the
  mildest. `size` is now the distance to the limit. `z_mm` of joined findings spans all
  their places, also in other operations.

- `gcode.bridges` results changed where OrcaSlicer lays thick bridges over sparse infill.
  They are compared with the layer right below. Before, it was the layers under that one.

- `gcode.fill`, `gcode.coverage`, `gcode.twin` and `gcode.register` count layers from the
  bed or the raft. A file without its first layers no longer shifts all others. Parts that
  are printed one after the other share their layers instead of failing. An ironed top
  surface no longer reads as a missing layer. `gcode.fill` cuts the last layer where
  slicers do, also when the part ends in the middle of it. When the model has a face in the
  middle of a layer, the slicer may print it there or not. The layer is then compared with
  the side that it follows and gets the new reason `face`. Before, a thin wall that ends
  there could read as over-extrusion. Layers that consist of walls over air for a good part
  are left out like those with bridges, because slicers lay such walls thicker.

- `model.transform` turns and mirrors the arcs of a CNC path. Their centres stayed where they were: a hole milled
  round (20, 0) was written round (-5, 25) after a quarter turn instead of (0, 20), without a warning. Other arcs
  were refused by `cam.post`. A mirrored path swaps G2 and G3 now, and the summary says that climb milling becomes
  conventional milling. `bbox_min_mm` and `bbox_max_mm` count what the arcs reach. When a path no longer starts at the
  work origin, `cam.post` names the place at which to set the origin of the machine instead. A path that an older
  version has turned or mirrored and stored keeps the wrong centres: move the original again.

- An exact part has the size of the fitted outline that it is made from. After `sketch.spline_fit`, a scale or a
  mirror of `model.transform` moved only the drawn points. `part.extrude`, `part.sweep`, `part.surface_fill` and
  every other operation that builds an exact part still used the first curve, so an outline traced in inches and
  scaled by 25.4 gave a part of 2.5 mm instead of 63.6 mm. The same holds for an outline on a drawing or a sheet.
  An outline that was stored after such a move still has the first curve. An exact part from it is refused now:
  move the original again.

- A sketch with named dimensions (`dims`) can be moved, turned, scaled and mirrored. It ended in `E_INTERNAL`. Named
  lengths that a constraint uses are scaled, whatever their name, other entries only when the name ends in `_mm`.
  Fixed points (`at_mm`) go along, and the constraints fit a mirrored drawing, also at the ends of arcs. A dimension
  can still be changed afterwards. When a length and an angle share one name, the length gets an entry of its own. The
  summary names such an entry, and also those that were not scaled because no constraint uses them.

- `draw.gdt` puts its table beside a drawing that was moved, turned, mirrored or scaled, not at the old place. The
  thickness of an unfolded sheet is scaled with its pattern, as in an exact sheet, and the summary states the new one.
  To cut the scaled outline from the same plate, pass its `thickness_mm` to `check.laser`. The summary also says that
  the dimensions of a scaled drawing state the new lengths, and that texts keep their words and stay upright when a
  drawing is turned or mirrored: a hole table still gives the old X and Y.

- `check.intent` looks for a `stop` from the home position on, the pose in which a joint prints. The
  parts have to block each other at `at_deg` and not before. A correct swivel always failed, because
  the search began at its other stop, and so did a lid that rests on its base when it is closed. A
  hinge with a negative stop passed although its parts were stuck together. The row shows the angle
  that was found, and the summary says in words what is wrong, also when nothing stops the joint.
  `reasons` holds these texts by requirement, and what is missing for one that could not be judged.

- `print.pip_hinge` results changed. With a stop the range also covers the side on which nothing
  holds the hinge (-180 to 30 deg for `stop_deg=30`, 0 to 30 before). Bodies that are higher than
  the axis meet earlier on that side. `asm.sweep` over the joint and the motion in `report.card` fail
  then and say between which angles: give the joint the range that is left. `min_gap_mm` is the
  smallest gap in the joint as printed. With a small stop angle it is less than the printer keeps
  open, and `W_PRINT_PIP_FUSE` names the smallest angle that works. `stop_z_mm` tells how high part a
  has to be for part b to land on it.

- `print.pip_swivel` results changed. It writes a stop requirement for each side and gives
  `min_gap_mm` as well. `ring_span_mm` is the length over which the first layers of the ring print
  in the air, and `W_PRINT_PIP_BRIDGE` warns when they can sag onto the tongue.

- Hinges, swivels and `gen.hinge_box` leave two layers of their printer empty where one part prints
  over the other. For a profile with layers of 0.25 mm or more the default gap was too low. It grows
  now, from 0.35 to 0.40 mm for 0.28 mm layers. A gap given in the call stays, with a warning. The
  requirement names the printer, so `check.intent` counts that printer's layers.

- Walls, gaps and spans at their limit pass. The last digit of a computed length made `check.fdm`
  fail a gap of exactly 0.35 mm and `check.casting` a wall of exactly the minimum. `check.sla`,
  `check.sls`, `check.mjf`, `check.dmls`, `check.cnc`, `check.molding` and `check.weld` had the same
  fault. A length that misses its limit by up to 0.001 mm meets it. One that is measured less exactly,
  like the wall of a tube, is near its limit then.

- Layer checks leave out a last layer that slicers do not print: what ends less than half a layer
  above the last full one. The round knuckles of the default hinge ended 0.0006 mm above a layer and
  failed `check.fdm` as too thin. The tip of a round top that a layer just cuts is no thin wall
  either. A sheet thinner than half a layer fails now also when it is alone. Plugins that use
  `LayerPlan` get the same layers.

- `asm.sweep` results changed. The summary says between which positions the parts overlap, and
  `first_overlap_deg` is the angle at which they begin to block each other. With `touch_mm` gaps and
  shared volume up to that depth count as contact, for parts from STL files. `contact_step_mm` finds a
  thin obstacle in the way of parts that keep touching, like a large lid on the edge of its base. A
  sweep in which the parts touch somewhere takes fewer poses and is up to four times as fast.

- `check.fdm` is much faster on parts with many separate small features. A plate with 64 domes takes
  4 s instead of 80 s.

- A summary that is too long ends after a whole word. It could end in the middle of a number.

- A face named with its part in front is the same face everywhere. On an exact part,
  `bracket::hole.wall` or `bracket@v2::hole.wall` meant the neighbour in the list of faces, without a
  warning, wherever an operation reads the triangles: `fe.voxel_static` held and loaded other faces
  and passed a bracket that breaks, `mesh.hollow` opened the bottom instead of the top, `mesh.smooth`
  kept the wrong end, `print.zones` and `gcode.coverage` looked at another wall, `check.fdm` gave the
  gap of another pair of bodies, `gcode.voxelize` cropped to the wrong face and `gcode.seams` passed
  the side that carries the seam. `fe.tet_static`, `fe.modal`, `fe.buckling`, `fe.thermal`,
  `opt.topology`, `print.plate` and `part.fillet edges=bracket::all` refused the part's own name.
  Meshes and plain face names were right.

- The face, edge, corner or body of another part or of another version is refused with both names
  (`E_PARAM_CONFLICT`). Many operations took the entity with the same number on the part they work
  on. A plane, an axis or a point of another part is still accepted. `slice.run zones=["lid::top"]`
  makes the zone on the model `lid` only. `print.plate` takes the face of a part of an assembly as
  `lid/lid.top`, as the other operations do.

- `mesh.hollow open_faces` and `mesh.smooth keep` refuse edges and corners, which were read as the
  faces with the same numbers, and `keep=all` keeps every face (it kept none). `gcode.voxelize
  region` takes faces and bodies only.

- `model.tag` and `model.intent` store a face without the name of its part, so tags and requirements
  stay valid under another name and in an assembly. Stored ones that have the name in front are read
  without it, and the next operation stores them without it. A requirement with a face of another
  part was accepted before and could not be checked, or was checked on the wrong part. `model.intent`
  refuses it now, and a stored one counts as not checked: make an assembly of the parts and name
  `<part>/<face>`. `fit.stackup` measures a stored dimension on the other part, as before, and says
  so.

- Two changes on a plain name are both kept. An operation that changes something saves the next
  version of its main input, whatever the parameter is called: `arch.opening wall=house` gives
  `house@v2`, and the second opening goes on from it. Results had names such as `opening1`,
  `boolean1` or `mate1` before, and a second call on the plain name started from the old model again.
  The numbers in the names of new faces count on as well (`opening2`). In a recipe the step
  `body: part.boolean a=$plate` saves `plate@v2` and no longer `body`. Write `$body` where a later step
  uses the result, and add `save: body` when something outside of the recipe uses that name: a `body`
  of an earlier run stays as it was. A step that reads such an old one by the name of another step gets
  a warning.
  A boolean that an operation of a plugin makes on its way with `ctx.call` leaves the part alone and
  saves `plate-boolean`: the name is for the result of the operation.
  - `arch.opening`, `asm.add_joint`, `asm.mate`, `part.boolean`, `mesh.boolean` results changed.
  - `mesh.boolean_exact`, `mesh.minkowski`, `sketch.boolean`, `sketch.fillet` results changed.
  - `sketch.offset`, `draw.dims`, `draw.auto_dims`, `draw.gdt`, `scan.register` results changed.

- An operation that makes something else leaves the name alone and saves `<input>-<operation>`. A
  second try of `opt.topology` or `arch.scale_for_print` starts from the same part again and not from
  the first result, and a part can still be weighed and exported after `asset.materials`. Pass
  `save_as` to choose the name yourself. The intersection of two parts counts as something else, so a
  look at how far `case` and `lid` overlap (`part.boolean op=intersect`) saves `case-boolean` and
  `case` stays the case. When the name of a part is close to the limit of 64 characters, its own end is
  cut and no longer the added operation or role.
  - `opt.topology`, `arch.scale_for_print`, `asm.pose`, `draw.sheet`, `draw.kerf` results changed.
  - `asset.materials` and `asset.uv_unwrap` results changed.

- Replies say which version was used. `meta.read` lists what the plain names of a call stood for
  (`block@v2`). When an operation answers with triangles for an exact part, the warning names the
  version that is still exact (`the exact part is bracket@v2`), and so does the refusal of an
  operation or a STEP export that needs an exact solid.

- Recipes say what each step has saved: the table `steps` has the column `model`. Steps that change
  the same step, such as three holes with `foreach` on `$plate`, make variants of one part, and the
  name means only the one that was saved last. The warning now names it and the others, whatever step
  was faster, and says how to get one part with all changes or a name for each variant. It is left out
  where every variant can be found under another name: each has a name of its own, or has gone into
  another part or an assembly, like two pins that are cut from one plate. A drawing, a zone for the
  slicer or an overlap does not hold a variant. Warnings of single steps are quoted up to 160
  characters and no longer cut at 80, often before their advice.
  - `design.run`, `design.optimize` results changed.

- A call that names an older version itself (`plate@v1`) is told that later changes are not in the
  result, also when its answer comes from the store: such an answer said nothing, or gave the versions
  of an earlier call. The warning has no retry then. A union that takes the newest version as its
  second part no longer warns that a version has moved.

- `draw.auto_dims` leaves a drawing that it has dimensioned already as it is and gives its table
  again. It refused such a drawing before.

- Operations of plugins declare a main input that is not called `model` with `@op(edits="wall")`, or
  with `derives="model"` when they make something else of it. `derives_when=("op", "intersect")` is
  for an operation that does so with one value only. `cadforai plugin test` says when the declaration
  is missing.
- Checks leave your models alone. `check.intent` and `report.card` turned a part with a `bed_face` requirement onto that
  face and saved it as its newest version. `check.regress` did the same with the result of every case that makes a model,
  so a case could pass once and fail the next time. `asm.sweep`, `check.laser`, `check.rules` and `cost.sheet` left copies
  and sections behind. What a check, a measurement or a report calls inside now gets no name or version in the project.
  The steps of such a call still find what they saved. Generators and recipes that you run yourself save as before.
  Slices and recipe runs inside a check are no longer the last ones that your next slice or run is compared with.
  A part that an earlier version has turned lists `model.align` as its last step in `model.history`: name the version
  before it, such as `part@v2`, to go on from there. Plugin operations without `produces` follow the same rule, but keep
  what they save with `save_as` or through a recipe. A copy that such an operation makes of a part is found by its own
  next calls under the part's name, as before, and is gone when the operation ends.

- Checks leave your files alone. A stored case that exports a part, draws it or posts a machine program wrote the newest
  version of the part into the file it names, at every run of `check.regress`. The same held for a requirement. The file
  now goes to `.cadforai/out/`. The steps after it read it under the name from the case, and assertions see that name.
  A design script or a plugin operation that opens such a file by itself has to take the path from the answer of the
  export (`files.out`, in a recipe `$export.files.out`). At that path it also finds, one by one, the other files that your
  folder holds. When it goes to the file by its name in the project, it would find your file and not the new one: it
  stops with `E_FILE_APART`, and the case, requirement or rule has the status `error`. The same happens when it lists a
  folder that lacks one of the files, when an OpenSCAD source names a file that the check has written, and when a script
  or a plugin operation deletes or moves away an export of yours before it writes a new one. Leave that out: an export
  replaces the file by itself. A file that a script or a plugin operation writes without the toolkit still goes where it
  says. `ws.gc` clears away the files that checks have written. It is refused inside a check.

- `null` for a parameter means that it is not given, for every operation. `material="material:pla", density_g_cm3=null`
  was refused because the two exclude each other, and `null` for a number was a type error. The default applies now, also
  the configured material or printer. `gen.bracket` still reads `holes=null` as no holes. In a recipe a step result that
  is null stays an error where the next step needs a value.

- A regression case guards the part you asked about. It names the part without its version, so `check.regress` checks the
  newest one, also when you measured `part@v1`, the name that replies return. `report.regress` has a new parameter
  `pinned=true` to keep the version, and names what it guards in `guards`. A comparison of two versions keeps the older
  one. `W_CASE_PINNED` warns when a case checks an old version of a part, as those of earlier versions often do. This
  includes the versions that a recipe or a script names.

- `report.regress` runs a case once before it adds it and says whether it holds. Cases for weight, stability, beams, bolts
  and other operations with alternative parameters failed at their first run. A case that cannot run and a misspelt metric
  are refused with the reason. The time limit is now 600 s instead of 60 s. `report.regress` results changed: a case that
  does not hold is described as `does not hold now`.

- A regression case whose call could not run no longer passes. `verdict != 'fail'` and `len(findings) == 0` are true of an
  answer that is not there, so a case with a deleted model, a misspelt parameter or too little time counted as passed.
  Assert on `ok` or `error.code` to expect an error. The same holds when a step could not run in a recipe, in a recipe
  inside a recipe, in an operation made of steps or in every run of a sweep, and also for requirements, rule packs and the
  cases of the plugin test kit. `failed` of `design.run` names the failed step of an inner recipe in `inner`.

- `check.regress` says why a case could not be judged: the case has the status `error` instead of `fail`, and a column
  `why` holds the error, for example that the model does not exist. When a case fails because of the verdict of its
  operation, `why` holds what the operation says. The cases that need attention come first in the table.
  `check.intent` does the same for a requirement on a metric that does not exist, and `model.intent` refuses such a
  requirement. An assertion of a case on `warn` reads the codes of the warnings; it always read an empty list.
  `check.regress` results changed.

- `report.regress` adds a case to `checks.cadforai.yaml` when the project keeps its cases there, and leaves the comments in
  the file as they are. It started a JSON file instead, and from then on the YAML file was no longer read. When a project
  has both files, both are run and `W_CASE_FILES` says so.

- A report card can no longer be made a regression case. The card runs the cases, so it ran itself again and again. In case
  files of earlier versions such a case works: the card leaves the regression cases out. Any other case, requirement or
  recipe that would run itself without end stops with an error that names the chain.

- Regression cases that several steps of a recipe add at the same time are all kept.

- `io.write` opens its file a second time when another call replaces it at the same moment. It failed now and then with
  `Permission denied`.

- A `pass` always shows the check behind it. An operation that judged nothing has no verdict.
  Some said pass on their own word before.
  `cost.fdm`, `cost.cnc` and `cost.sheet` results changed: a price is no judgement. `cam.face`
  and `cam.drill` have no verdict either.
  `design.run`, `design.optimize` and `opt.parameters` results changed. A pipeline without an
  assertion or a checking step has no verdict, and `design.checks_passed` counts what holds.
  `design.sweep` results changed: its verdict column is null then. Operations made from a recipe
  file say pass when the assertions of the recipe hold. They gave no verdict before.
  `draw.auto_dims` and `route.pipe` results changed. They, `flatten.surface`, `check.intent` and
  `report.card` list what their pass rests on. `Result(verdict="pass")` of a plugin without a check
  that has a limit is dropped.

- `scan.register` results changed. It passed as soon as the search stopped moving, also for a
  scan in inches, the mirror image or another part. It gives a verdict only against the new
  `max_rms_mm` now. `W_SCAN_MISMATCH` warns about such scans and names the likely unit, and
  `size_ratio` compares the reach of scan and model. The warning also comes when the scan fits
  better turned or mirrored, which small distances hide on thin parts, and it gives the turn.
  `accuracy.abs_mm` covers how far points may still be from their place. `tol_mm` defaults to
  0.001 (it was 0.0000001, which good scans often did not reach).

- `cam.pocket` and `cam.contour` results changed. `uncut_area_mm2` gives the area that the cutter
  does not reach. Slots, teeth and gaps between bodies that are too narrow for it are a warning
  with their place (`CAM_UNCUT`). Rounded inner corners are not.

- `check.casting` results changed. It reports undercuts, also walls that lean the wrong way, as a
  warning with their area and place. They passed before.

- `check.dmls` results changed. Metal powder in a void without an escape hole of the size in the
  printer profile fails, as `check.mjf` does. The profile's limit was never read.

- An escape or drain hole of exactly the size in the printer profile no longer counts as too narrow
  in `check.sls`, `check.mjf` and `check.sla`. Voxels read such a hole up to one voxel narrower, so
  it failed with trapped powder or resin. It is a warning at most now, which gives the width read.

- `fe.tet_static`, `fe.buckling` and `fe.positions` results changed. They judge the safety factor
  by the rule of `fe.voxel_static`. A part loaded beyond yield, or a column beyond its critical
  load, fails instead of returning no verdict. `fe.buckling` also fails a short column that is
  crushed before it buckles (new `safety_factor`) and warns when yielding makes the elastic
  `critical_load_n` too high. A factor that is too uncertain to pass comes with the reason and the
  factor that is enough. The new `accuracy.stress_rel` allows for what coarse elements miss, up to
  half of the stress at a small hole or fillet, and the warning names its radius and a better
  `size_mm`. `fe.positions` gives the worst verdict of all positions and lists each one.
  `fe.tet_static` is `incomplete` when the part moves by more than 5 % of its size, with
  `W_FE_LARGE_DISPLACEMENT` in place of `W_ESTIMATE`.

- `fe.voxel_static` names the radius of a hole that spans only a few voxels, and the `voxel_mm` it
  needs. It called the round wall a sharp inner corner. An edge between flat faces counts as sharp
  from 20 degrees on (30 before), because its stress is read too low as well. Exact solids with a
  small hole or inner fillet no longer need many gigabytes of memory.

- `calc.snap_fit` results changed. Without `deflection_mm` the strain is not judged and the verdict
  is `incomplete`. It compared the limit with itself and always passed.

- `calc.bearing_life` is `incomplete` for loads above half of the dynamic rating or above the static
  rating (new `c0_n`), where the life formula does not hold.

- Tags and requirements stay on the faces, edges and bodies they were put on, and on the lines of
  sketches and drawings. After a boolean, a tag on one hole could mean another hole, or also the
  floor of a new pocket, and `check.intent` passed a part that was wrong. The toolkit now follows
  each face through every step, on meshes and exact parts. A tag set by a direction, a filter or a
  point means the faces it picked then, also when the part is moved, turned, placed in an assembly
  or moved by a joint. That holds for `box::lid/mount`, the tag of a part read through the
  assembly, as well. Only `all` and `faces(all)` mean whatever there is. Forces, pull directions
  and planes in a requirement turn with the part. When the faces are gone or were merged with
  others, `W_TAG_LOST` or `W_INTENT_LOST` says so. A requirement on the distance of two faces is
  lost when a cut leaves them on different parts. It used to go on with one hole and compare its
  diameter.

- A filter in a requirement, such as `faces(type=cyl)`, goes on taking in faces that are added
  later, where the check looks at every face: in a `min_wall`, a `no_seam` and similar kinds, and in
  the `region` or `select` of an `assert`, for example to count the bores. In a union it covers the
  faces of both parts. A load, a support, a fit or a dimension stays on the faces it was put on. The
  new warning `W_INTENT_PARTIAL` names new faces that match its filter.

- A requirement of kind `assert` stays on its faces as well. It kept its selectors as plain text
  and could pass because of another hole. Its `with` needs no model any more: the model that is
  checked is meant, also where its own name stands in front of a selector. That used to measure
  the newest model of this name. A word that names no model means a tag, a line of a drawing or a
  part of an assembly. A selector that picks nothing is refused at once, unless it is a single word
  where a model can stand: that is taken for a model you save later. In an assembly the requirement
  speaks of the part it came with, not of the whole assembly.

- Moving, turning or mirroring a part keeps the numbers of its split faces (`top~1`, `top~2`) and
  shared edges. They were numbered again by position, so a name could go to another face. On a
  mesh, two closed edges between the same faces, such as the ends of a handle, could swap their
  numbers when the part was only stored. They are numbered by their centres now. The filters
  `nth=`, `in=` and `x>5` use the centre of a closed mesh edge as well.

- `mesh.boolean` results changed. Faces that share one name are numbered by position (x, then y,
  then z), as the description says and as `mesh.boolean_exact` and `part.boolean` do. It used to be
  the order of the operands. A cut face never joins one of an earlier step any more. The number in
  a default feature name such as `split3` is one more than the highest on the model. It was the
  count of such features, so a third trim could get the name of the second.

- `print.support_blocker`, `print.split_for_bed`, `part.split` and `mesh.split` no longer end their
  summary with "(tag lost, intent lost)" when nothing is lost, neither do recipes with such a step.
  A blocker is a separate body, and a tag that one of the pieces has is still there. The warning
  says on which piece. The same goes for drawings, sections, flat patterns and moulds of a tagged
  part. A tag that only the tool of a boolean loses is named as the tool's ("tag lid of b"), and
  long lists of faces are quoted with their number. What is about all of a cutting tool, such as its
  largest mass, no longer goes over to the part it cuts. A part that is only looked at, as the one
  whose edge `part.sweep` follows, no longer gives its tags to the result. `gen.hinge_box` results
  changed. One warning instead of two says which of its models has which requirement.

- Limits and formulas read units correctly. A limit is converted into the unit of the name it is
  compared with. `l10_h >= 2000h`, `time_h <= 90min`, `capacity_ml >= 250ml` and
  `radial_margin_um >= 50um` compared hours with seconds or millilitres with cubic millimetres
  before, so a part that breaks its limit could pass and a good one fail. `5000N*mm` is 5000 N mm
  (it was 5), `5mm**2` is 25 mm2 (it was 5) and `sin(30deg)` is 0.5. A failed limit is shown in the
  unit that was compared. This holds for recipes, searches, rule packs, `assert` requirements,
  regression cases, the radius of `gen.vessel` and `calc.expr`, which now names the unit of its
  value. Recipes with such limits can get another verdict than before.

- Names in formulas count with their unit. A parameter or an output gets the number in the unit of
  its name, so `"time_h": "=90min"` is 1.5. A variable may end in any spelling of a unit, such as
  `limit_kn`, `length_cm`, `vc_m_min` or `torque_ft_lb`, also in a rate such as `slope_mm_per_m`,
  `load_kn_per_bolt` or `tolerance_ppm`, while `box_l` and `box_h` stay plain numbers in
  `100 * 19 * vars.box_l`. A rise such as `max_temp_degc - 20C` is compared with `45K` and with
  `vars.limit_k` as a difference, and `spindle_rpm * pitch_mm` is a feed in mm/min. The simplest
  rule is to end every name in its unit and to leave conversions out. The guide "Pipelines and
  intent" lists what each spelling means.

- What a formula converts by hand is not converted again, in one step or in several, with a
  percentage, a safety factor and in sums: `vars.load_lbf * 4.448 / 1000 <= 2kN` compares two loads
  in kN, `volume_mm3 * vars.infill_pct / 100 / 1000 <= 50ml` two volumes in ml, and
  `vars.hours * 3600 + vars.minutes * 60` is a time in seconds. Constants of handbooks are read with
  their geometry: `31.42 * vars.d_cm` is a circumference in mm, as before.

- Formulas refuse what has no clear answer, and the error says how to write what is meant: values of
  different kinds (`mass_g <= 5mm`), a factor that converts to a third unit (`time_s / 60 <= 5h`)
  or can hold a conversion (`"load_n": "=vars.load_kn * 250"`), ten between mm and cm
  (`length_mm / 10 >= 1cm`), so many mm on each metre or a plain number (`bow_mm / vars.span_m <= 3`),
  one beside a percentage (`1 + vars.shrink_pct`), names such as `box_h`, `time_min` or `length_in`
  beside another unit of that kind, a letter that is both a unit and a variable (`2t` with a
  variable `t`), and arithmetic or an order comparison on text. Numbers in quotes are numbers.
  `inner + 2*wall` with `"50"` and `"2"` is 54 (it was 5022), and `"10mm" <= "9mm"` is false.

- A limit without a verdict no longer passes. `l10_h >= 20,000h` and `min_gap_mm >= 0,35mm` passed
  whatever the part was, because the comma makes a pair of values. They are refused now, and an
  assertion that gives a list or only calculates a number (`abs(size_mm[0] - 50)`) fails. In
  `check.rules`, `check.intent` and `check.regress` a limit that cannot be evaluated has the value
  `E_EXPR_INVALID` instead of false, and the summary gives the reason. `design.sweep` warns with the
  reason, too.

- New units: `kWh`, `mg`, `oz`, `ppm` and `permille`. Formulas also take `100m/min`, `9.81m/s2`,
  `60N*cm` and a blank before the unit (`mass_g <= 17 g`). `meta.units` results changed: the lists
  of spellings are longer.

- Replies keep four digits of small values. The fixed step of a unit (0.01 MPa, 0.01 mm4,
  0.1 mm/s) showed a pressure limit of 0.016 MPa as 0.02 and a speed of 0.03 mm/s as 0. Joint
  positions (`asm.solve`, `viewer.selection`, `viewer.notes`, `viewer.views`), 4 x 4 transforms,
  the best values of searches, the values of `calc.expr` and `meta.units`, and recipe outputs
  without a unit in their name keep all digits that the next call needs. `calc.expr` answers 237.65
  for 237.35 + 0.3 instead of 237.7. A solved linkage closes again when its pose is passed to
  `asm.pose`. The computed values are the same, only the digits shown are different. A long
  history table of `opt.topology` no longer fits a normal reply and shows its first 12 rows:
  - `asm.cam_follower`, `asm.solve`, `asm.sweep`, `asm.velocity`, `asset.uv_unwrap` results changed.
  - `calc.beam`, `calc.bolt`, `calc.expr`, `calc.gear_pair`, `calc.pin`, `calc.plate` results changed.
  - `calc.snap_fit`, `calc.spring`, `calc.thermal_expansion`, `calc.torsion` results changed.
  - `cam.contour`, `cam.drill`, `check.laser`, `check.sheet`, `check.turning` results changed.
  - `cost.cnc`, `cost.fdm`, `cost.sheet`, `fit.check`, `fit.gdt_stack` results changed.
  - `fit.stackup`, `fe.buckling`, `fe.positions`, `fe.tet_static` results changed.
  - `fe.voxel_static`, `opt.topology`, `gcode.read`, `gcode.stats` results changed.
  - `gcode.thermal_history`, `gen.hinge_box`, `mesh.smooth`, `measure.deviation` results changed.
  - `model.convert`, `mold.split`, `scan.register`, `std.gear_helical`, `std.worm` results changed.
- A stored answer is used again only while everything it was made from is unchanged. This now covers zones, prints and
  parts that a call or a requirement knows only by name, files named in a text, the default material and printer, the
  currency, OpenSCAD includes that were missing, and whatever inner checks read. When an inner check failed for a
  temporary reason, such as a locked file or a full disk, the same call checks again. The run after a change gets its
  own result ID, and the earlier ID keeps the earlier answer, also for operations defined in your own script or
  notebook. Answers stored by earlier versions are calculated once more. Saved models and results of earlier versions
  stay readable.

- An edit without `save_as` belongs to the model named in the call. Two models with equal content each get their own
  new version. `model.info` answers for the name and version it was asked about and names the operation that made it.

- `model.script` runs again after a change to any file its script opened, asked about or listed, in any folder, to a
  module or installed package it imported or a model it loaded, and after a file it wrote was deleted. A script runs
  every time when it starts another program, opens a network connection, calls an operation that is never stored, such
  as `io.write`, or changes what it looked at, such as a counter in a file.

- Calls that a design script makes itself (`cad.call`) use the default material, printer and other defaults of the
  session or recipe the script runs in. They were ignored before. What the script sets with `cad.session(...)` goes
  first.

- The default printer of a recipe reaches every step. `fe.voxel_static` with `infill=homogenised` took the shells and
  infill of the project's default printer instead. `check.sla` and `check.sls` refused a recipe whose default printer
  prints filament, although they accept it as the default of a project. They now warn and use a printer of their own.

- `cadforai ws gc` and `ws.gc` refuse to run in a folder that nobody named (`E_WS_NOT_NAMED`).
  They delete old versions for good, and without `--ws` that could be the project open in the
  viewer or one above the current directory. The error gives the folder and the words that name
  it. Jobs, recipes, servers, plugins and design scripts follow the same rule. An empty `--ws`
  (a variable that is not set) or `workspace=""` names nothing, also when a server starts.

- The first calls of a session work when a client sends them together. Calls that load parts
  of the same package (build123d, scipy, shapely, pyvista) used to get in each other's way.
  They failed with an internal error or the advice to reinstall the package, and some packages
  stayed broken until the server was restarted. Calls now load outside packages one after the
  other, and so do the threads of a single call. On the command line `check.intent` could report
  a healthy part as failed for this reason. An error about a package that was loaded only in
  part, or about the toolkit itself, no longer asks to reinstall anything.

- A relative file name means the file in the project folder, where `io.write` puts it,
  and only then one in the current directory. It was the other way round, so a part could be
  exported and an older file of the same name read back. A path that leads out of the project
  folder, such as `../part.stl`, still starts at the current directory. `W_FILE_SHADOWED`
  names the second file when a name means two. A server skips a file outside the workspace
  when the project has one of that name. It used to refuse the call.

- A design script (`model.script`) and code in plugin operations that call the toolkit
  themselves read and save models in the project of the call. They used the project
  named by `CADFORAI_WORKSPACE` or the session, even when the call was for another one.

- When nobody names a folder, the first reply of a process shows the one it used in
  `meta.workspace`, on the command line, in Python and in servers. `W_FOLDER_ASSUMED` warns
  when models go to the project of the viewer or to a new project, and `W_VIEWER_CLOSED`
  when they go to the one it showed last. Both say how to choose another folder. A warning
  also tells when a named home or system folder was replaced by the per-user default. The
  order in which folders are considered has not changed. The daemon now follows
  `CADFORAI_START_DIR` too.

- `cadforai run` and `cadforai verify` treat a folder that nobody named as single commands do.
  Scripts, plugins and tool settings of a project shown in the viewer stay off until the user
  trusts the folder. Until now `run` used its scripts anyway. A folder named with `--ws` works as
  before. `model.script`, and an operation of a plugin that was left out, say when this is the
  reason. The error no longer asks to fix the plugin.

- Clients of one HTTP server (`serve mcp --transport streamable-http`) no longer share the
  folder and the default parameters set with `cad_session`. One client's material used to
  change the masses another one got. A client that sends no session number cannot set
  them any more and passes the parameters with each call. A move the agent asked for is no
  longer reported as a change made in the viewer. A server that refuses `model.script` names
  `--allow-scripts` as the way to allow it, not a setting in the viewer.

- IGES files written by `io.write` name CAD_For_AI as their author. Until now the header
  held the login name of the computer's user.

- `print.arrange` puts every model on a plate. Repeated models are numbered past the
  names other models already have. Before, `leg`, `leg` and `leg_2` lost one part.
  Parts that fit the bed as given are placed instead of refused, beside others when
  there is room. A bar longer than the bed is turned as far as it takes to fit.

- `print.split_for_bed` results changed. Every cut gets dowels. Cuts at positions such
  as 116.667 mm often had none. Each loose body gets two of its own, placed far apart,
  also in frames, tubes, profiles and bars that lie at an angle. The new list `bodies`
  counts the separate bodies of each part. Warnings name joints with room for one dowel
  only or for none. Such a joint stops the call only when its cut gets no dowel at all.

- `print.relieve_first_layer` results changed. Walls, ribs, pins and webs keep their full
  width where the inset would leave less than one printed line. Before, they lost their
  first layer without a warning. The new table `kept` lists these places, and a warning
  gives the largest inset that relieves them too and the model version to repeat with. A
  part with no wall wide enough for the inset is refused with that value.

- `print.support_blocker` boxes for a slot, pocket or cross hole reach 0.5 mm above the
  roof. Slicers put supports under the first layer of the roof before. Faces that are flat
  only to rounding, as after an STL import and a turn, get a box 1 mm thick. Make blockers
  for such regions again that an earlier version saved.

- `print.fit_gauge` cuts the corner that marks the smallest fit. Loose hinge samples carry
  1, 2, 3 and more notches to tell them apart.

- Replay original built-in acceptance cases with the contract kit. The kit and
  `meta.validation` now read both named and numbered columns in expectation paths.

- `gen.hinge_box` results changed. Verify the pin and pocket references before
  marking component-only warnings resolved. Keep print checks on the complete
  box and check the moving clearance on the assembly.

- Keep the default and optional B-rep installations on build123d 0.14.x.
  This restores the OCP imports used for solid modeling on a fresh install.
  Select optional native dependencies according to Linux ARM64 wheel availability.

- Prioritize exact names in the manual when a longer operation shares the same
  prefix. Improve discovery for CNC machinability, structural supports under
  distributed and point loads, and thin walls before printing.
  Keep numeric search terms distinct so sheet and fit searches retain their results.

- `cost.fdm`, `cost.cnc`, `cost.sheet` and `check.mjf` example results changed.
  Additional examples demonstrate geometry-based estimates and the section
  margin of a cube above the configured powder-bed limit.

- Sweep structural members with mitered cuts, route pipes with tangent
  bends, and read KiCad and IDF board outlines. All built-in operation
  interfaces now have implementations. The plugin recipe demonstrates
  a separate interface supplied by the workspace.

- Construct walls, openings, slabs and stair flights. Import placed IFC
  building elements and prepare print-scale meshes with adjusted walls.

- Align scans and report ambiguous poses. Generate revision-checked text
  maps of wall thickness and deviation. Add USD scene import with the
  optional OpenUSD bindings and support local composition layers.

- Paint faces, unwrap UVs, bake textures and compare surface levels of detail.
  The validation kit includes both endpoints of a relative acceptance band.

- Add five-axis, turning, casting, metal and polymer powder, thermoforming and
  weld checks. Display compact numerical results with full values on hover.
  Correct the empty area band at a zero minimum draft.

- Generate three-axis facing, pocket, contour and drill paths. Write local
  NC files and verify motion, feed time, arcs and endpoint readback.

- Pack cutting contours on stock with verified clearances. Generate complementary
  core and cavity meshes and sample interference when opening the mold.

- Form press features, jogs and mitered flanges. Develop planes, cylinders,
  cones and open triangle patches with a check for edge strain and overlap.

- Calculate FDM, CNC and sheet costs using supplied quantities, G-code,
  part geometry and unfolded outlines. Report currency and estimate sources.

- `measure.gdt` results changed. Tied points on a tolerance plane are selected
  consistently across platforms. Add plate dimensions, geometric tolerance frames and scaled vector PDF sheets.
  Bind new projections to the source revision. Check flatness, parallelism,
  cylindrical position and signed stacks with position zones.

- Optimize bounded design variables with constraints and an evaluation history.
  Distribute material on a voxel grid and verify the stiffness of the exported solid.

- `fe.tet_static`, `fe.modal`, `fe.thermal` and `fe.buckling` results changed.
  Quadratic solid analyses now include full field data and bounded, revision-specific
  samples for the local viewer. `fe.positions` compares voxel solves across a joint range.

- Calculate bearing rating life, fatigue margins, pin loading and weld throat stress.
  Report independent peak yield checks when fatigue inputs include yield strength.

- Generate keys, dowel pins, external retaining rings and stock sections. Estimate
  O-ring gland fill and squeeze. Export UNC and trapezoidal single-start threads
  as meshes or swept solids with either hand.

- Add bevel and helical gears, synchronous pulleys, roller-chain sprockets and worm ratio calculations.
  Belt and chain tables are searchable with `std.lookup`.

- Solve linkage closures, compute point velocities and sample cam followers.
  Assemblies and the viewer now accept ball, planar and cylindrical joints.
  Each axis retains its own absolute reading when a pose is saved.

- Generate a hinged box with a movable assembly, cable clip, modular grid bin or bored knob.
- `check.intent` results changed. Solid-zone checks now pass their actual reach to
  `gcode.coverage`. Explicit face selections also accept a `reach_mm` override.
  Fill-only intents check the filled area without requesting a missing direction.

- Split oversized prints with optional alignment pins using `print.split_for_bed`.
  Pass `print.support_blocker` zones to `slice.run` for local support exclusions in
  OrcaSlicer and PrusaSlicer. Estimate layer times and voxel reheating with
  `gcode.thermal_history`.

- `mesh.boolean_exact` clips small triangle meshes with rational arithmetic.
  `mesh.retopology` results changed. A consistent processing order stabilizes the
  closed triangle mesh and separate OBJ with optional quads across platforms.
  `sdf.from_mesh_blend` rounds mesh edges and `sdf.sculpt` accepts indexed mesh inputs.
  `sketch.spline_fit` turns ordered samples into open or periodic profiles.

- Move a planar face with `part.move_face`, apply a radius profile with `part.variable_fillet`,
  or add material to an open surface with `part.thicken`.
- `part.surface_fill` results changed. In addition to patch area, the operation reports
  the number of solid bodies and remaining free edges after sewing.

- Long CLI and MCP descriptions keep a runnable example alongside the inputs,
  output keys and limitations. Request the schema for types and default values.

- The viewer can replay the first sampled overlap from a motion report.
  A slider touching its guide can now show the later collision with its
  stop separately from the initial contact and deepest measured overlap.

- `fe.voxel_static` results changed. Compare two voxel resolutions on the same
  model or printed toolpath. The primary field stays separate from the coarser
  solution. Solver convergence and response changes are reported independently.
- `slice.run` results changed. Return layer coverage, a CSV, settings readback
  and the exact G-code digest. Callers can require a minimum fill ratio,
  a number of evaluated layers and a matching settings block.

- `check.sla` and `check.sls` results changed. Enforce an outlet count by
  cavity, allow for diameter loss, locate peak resin layers and check powder
  section thickness against explicit limits.
- `check.cnc`, `check.laser`, `check.sheet` and `check.molding` results changed.
  Include setup allowances, drill reach, kerf variation, blank size, bend
  allowance differences and molding shrinkage in manufacturing reviews.

- `part.defeature` and `part.thread` results changed. Audit material added
  and removed by an edit, reject excessive changes and check whole pitches
  after trimming a left- or right-hand groove.
- `gen.bracket` and `gen.enclosure` results changed. Reserve seating room by
  each bore and test lid fit over a tolerance range. The primary enclosure
  output is correctly described as an assembly. A screw lid can lift after
  fastener removal when a lift stroke is requested.

- `calc.bolt`, `calc.plate`, `calc.gear_pair` and `calc.snap_fit` results changed.
  Check bounded torque and friction, minimum bolt preload, bending and travel
  limits, contact ratio and maximum insertion force with explicit assumptions.
- `std.screw`, `std.thread`, `std.gear` and `std.spring` results changed. Model
  left-hand threads and screen fastener stacks, gear rims and spring guides
  and pockets. Supplied geometry limits have independent check verdicts.

- `asm.sweep` results changed. Bound relative surface travel with
  `max_relative_step_mm` and replay the first positive overlap separately
  from initial contact, even on a sliding guide.
- `fit.check` results changed. Measured diameter ranges can be checked directly
  with independent uncertainty allowances and a parallel-axis offset.
- `mesh.remesh` and `mesh.minkowski` results changed. Subdivision verifies
  topology and geometry before saving. Mesh sums validate their placed bounds
  and support a triangle product budget.

- New gearbox samples have two fixed gear posts with shoulders and named surfaces.
  Existing projects keep their geometry. Assembly bounds follow the placed geometry
  of rotated parts, so a reopened gearbox reports the same size as its measurements.

- Cached descriptions of all built-in operations and reserved interfaces can load
  before NumPy or the geometry engine. Initial discovery still indexes file readers,
  writers, fixtures and diagnostic codes. Existing operation names, parameters,
  examples and result fields are unchanged.

- Desktop 0.1.3 adapts the Projects and model windows to small displays at startup.
  Keyboard-only desktops can scroll menus to the last option. In short views the
  cube, toolbar and section controls leave the middle of the model open for picks.

- Related output versions become visible together, including on cache hits and
  for multipart scripts. An empty viewer now opens a newly generated sliding
  enclosure with its motion controls even when the parts take time to save.
  New cache entries check the geometry bound to each saved revision after a
  project restore or cleanup.

- Revision controls stay readable beside the inspector in narrow windows. Long
  dropdown menus on supported desktops keep the focused option in view. Keyboard
  navigation inside an open list leaves the current model and print bed unchanged
  until you choose an option. Undoing all print-bed changes back to the opening layout
  now clears the discard prompt unless the plate name also changed.

- Launcher 0.1.5 verifies the candidate's MCP tools before activation on supported
  installations and repairs. `connect self-test --engine-only` tests that engine directly.
  The managed command and Claude Desktop extension 1.1.0 can report setup error 41001
  to the requesting client even when the engine cannot start.

- The MCP extra now selects SDK 1.21.1 or later below 3 and includes Tomli on Python 3.10.
  Windows stdio on SDK 1.x can load the geometry libraries after repeated starts.
  `cadforai connect self-test` verifies all seven tools, a measured cube, the stored result
  and a pipeline assertion. It distinguishes missing dependencies from a failed SDK import.
  The desktop keeps repair instructions visible while you copy the client test request.

- `viewer.views` results changed. A signed bookmark can include the surface
  appearance, light angle, zebra density and ambient shading. Earlier bookmarks remain readable.

- `fe.voxel_static` results changed. Registered solutions include
  `files.field_samples` with undeformed coordinates, von Mises stress and
  displacement magnitude. The complete numerical archive remains in `files.field`.
  The viewer can display the samples on the saved revision in **Checks**.

- `meta.validation` results changed. Replays use isolated projects and report
  evaluated and skipped expectations. Installed tool failures are errors.
  Slicer examples opt into live execution with `live_tools=true`.
- `check.intent`, `check.regress` and `design.run` example results changed
  to exercise passing and intentionally failing checks.
- `model.history`, `ws.models` and `ws.info` example results changed to inspect
  saved revisions. Every implementation has examples with expected results.
  The catalog lists verification fields and replay commands.
- Long default descriptions group arguments and retain metric names and notes.
  Use `--examples` or `--schema` to see every parameter description.

- `gen.enclosure` results changed. Sliding lids have a movable joint and screw lids
  report their hole pattern. The viewer groups newly generated construction steps.
- `part.defeature` results changed. Simple imported holes with complete circular
  boundaries can be reviewed and filled together. Inspect `inferred_refs`.
- `fit.check` results changed. Check a parallel-axis offset and an optional radial
  clearance requirement independently of the size limits.
- `mesh.remesh` and `mesh.minkowski` results changed. Limit subdivisions and
  body combinations per call and check growth and placement before export.

- `check.sla` and `check.sls` results changed. Opening totals remain available.
  The venting check now evaluates each chamber and reports its location.
- `check.cnc` results changed. Compare actual hole depths against listed flute
  lengths and optionally require matching drills. Missing hole data is explicit.
- `check.sheet`, `check.laser` and `check.molding` results changed. Inspect the
  controlling sheet dimension and the web remaining after kerf. Invalid limits
  and missing sample evidence no longer produce a misleading pass.

- `calc.bolt`, `calc.snap_fit` and `calc.plate` results changed. Check a range of
  nut factors, require a releasable latch and inspect limits on thin-plate estimates.
- `calc.gear_pair` and `std.gear` results changed. Read the signed assembly ratio,
  forces and path of contact. The viewer's sample requests a lighter tooth mesh.
  The default gear generator retains its original precision.
- `calc.spring` and `std.spring` results changed. Use `compression_mm` to evaluate
  force, stress and working height, then build the corresponding installed geometry.
- Stored parameters now use content hashes for direct Python model inputs. This avoids
  duplicating geometry caches when measuring models or building assemblies.

- Fixed precision loss in `cad_show`, `cadforai show` and Python `show`. They preserve
  the stored numbers in measurements, checks and findings. Dot paths also accept zero-based
  vector and row indices. Motion replay retains full joint readings in regular responses.

- `fe.voxel_static` results changed. Individual loads and fixture reactions now include
  force and moment vectors, point offsets and shared constraints. Distant point and
  vertex selections are rejected by default. A large displacement leaves a linear
  check incomplete unless a check already failed.

- `asm.sweep` results changed. Adjust linear sampling with `step_mm` and inspect actual step
  sizes, the mesh clearance lower bound and unresolved intervals. The first detected contact
  and a suspect interval include replayable poses. The local viewer opens these from Checks.

- `report.diff` and `report.regress` example results changed to use freshly measured
  setup results. Structured descriptions expose a one-based `result_from` mapping.

- The default B-rep dependency selection includes Linux ARM64 and Intel macOS on Python
  3.11 through 3.14, matching the available OCP wheels.

- Fixed startup on Python 3.11 by creating fresh read-only mappings for configuration,
  operation examples, slicer jobs and model metadata. Added an isolated installed-wheel
  check for the packaged viewer, documentation, geometry, file formats and MCP.

- `viewer.notes` results changed to include the notes revision and signed conversation messages.
  Supply `base_rev` with an answer to catch intervening changes. The existing note columns
  and latest answer remain available to earlier clients.

- `gcode.fill` results changed to report how many layers were excluded, how many contributed
  to the minimum, missing layers and the reason counts. The CSV names each exclusion.
- `gcode.twin` results changed along with `gcode.fill` to return an incomplete verdict when
  no layer can establish a minimum fill ratio. Failures still take priority.

- `std.screw` and `std.spring` results changed. Partial thread faces retain their real length,
  and ground spring bounds are checked against the trimmed ends. Added plain shank and
  total lengths, spring travel and the actual active pitch.
- `std.thread` and `std.gear` results changed to report adjusted thread diameters, base pitch,
  tip width and tooth-root space. Gear point budgets include the minimum root arc subdivision.

- `part.thread` results changed to report entry direction, endpoints, end relief and removed
  volume. Blind tapped holes are threaded from the open end, including holes opening downward.
- `part.defeature` results changed to list removed and neighbouring face references. Partial
  indexed holes require explicit review before the operation can fill or extend them.

- `gen.bracket` and `gen.enclosure` results changed. Brackets list hole locations and check
  T-flange fillet room. Enclosures report per-part volumes and engagement. They protect
  the floor from blind hole tips and reject slide and snap clearances that lose engagement.

- `check.sheet` and `check.molding` results changed. Sheet reports locate all failing
  measurements, including round holes made of several arcs. Molding checks expose their
  effective limits and support the nominal wall from a selected process profile.

- `check.cnc` and `check.laser` results changed to show travel or bed fit, including
  setup-specific turns. Unknown stock thickness leaves a specified thickness limit unchecked.

- `check.sla` and `check.sls` results changed to report printer capacity and possible Z rotations.
  Powder checks now measure the minimum gap even when bodies are more than 10 mm apart.

- `mesh.minkowski` results changed to report size, area, triangle count and remaining bodies.
  Disconnected inputs now use a union of component sums and report progress between pairs.

- `mesh.remesh` results changed to use bounded planar subdivision. The operation checks
  the triangle budget before each pass and reports volume and surface area changes.

- `fe.voxel_static` results changed to report moments, force resultants, energy and actual
  grid size. Force balance now uses the sum of nodal force magnitudes so nearly opposing
  loads do not produce a false failure. A separate moment check can reject an unbalanced couple.
  The safety factor is compared before display rounding. The field file includes the
  applied loads and support reactions needed to check the balance independently.

- `calc.plate` results changed for simply supported rectangles and circular plates with
  strongly negative Poisson ratios. Use `solver="table"` to reproduce prior rectangular estimates.
- `calc.bolt`, `calc.gear_pair` and `calc.snap_fit` results changed to show stress and proof
  margins, individual gear stresses, undercut risk, remaining travel and ramp locking.

- `fit.check` results changed to include allowable limits, mesh wall extrema and conservative
  clearance ranges. The default still checks fitted diameters. Use `basis="surface"` for facets
  and set independent hole and shaft variations to check the full diameter intervals.

- Bundled an OpenAPI contract and two geometry schemas with the local viewer. Added checks
  for ambiguous JSON fields, repeated query parameters and non-finite numeric input.

- Added **Previous connections** in the local viewer. People can preview and restore
  the managed CAD entry while keeping unrelated client settings and permissions intact.

- Added MCP `cad_describe` options for structured JSON, local availability, setup steps
  and every example with expected results. Existing text requests keep their original format.

- Recorded example results changed for `model.info` and `design.run`. Added isolated setup
  calls for a tagged revision and a baseline comparison that intentionally fails its volume limit.

- Recorded example results changed for `asm.sweep`, `check.intent`, `measure.mass`, `model.intent` and `model.script`.
  New cases cover a linear slide, a reversing path, advisory limits, measured dimensions,
  assembly mass and unit conversion.

- Reference results changed for `asm.interference` and `asm.sweep`. A shared hinge edge
  now stays in contact through floating-point rounding. The example uses 145 poses on
  both Windows and Linux and retains the incomplete clearance verdict.

- Added local loading and transfer progress, cancellation during import and revision
  changes, and a way to resume a large preview without losing the camera angle.

- Added a six-sided section box with adjustable millimetre limits, selectable cut points
  and saved-view replay.

- Added wall-thickness samples and overhang maps in Details, with matching optional CSV output
  from `measure.thickness` and `check.fdm` for agents.

- Added automatic change highlighting on live solid saves and a linked side-by-side comparison
  that preserves both revisions while work continues.

- Added a keyboard command palette for viewer actions, saved revisions and faces, plus
  selection framing and three mouse layouts.

- Added signed camera and pose bookmarks, focus mode and `viewer.views`. A `viewer.focus`
  callout can offer a saved view without moving the human's camera automatically.

- Added Undo for deleted review notes. Restoring a note recovers its signed identity and reply.

- Added a 3D print-bed editor with dragging, face-down placement, undo, revision checks
  and named FDM profiles shared between the local viewer and the CAD API.

- Added `print.plate` for editable build plates. `slice.run` and `gcode.fill` now accept
  a checked plate and retain its placement. Mechanical assemblies still require explicit
  part selection or conversion before use as a print layout.

- Results changed for `gcode.fill`. The summary distinguishes all compared layers from the
  subset used for the minimum ratio. The numerical results and thresholds are unchanged.

- Added keyboard access to all 26 cube directions, portable slicer paths and comparison of local
  slice profiles. The viewer can recover from a failed graphics or geometry update.
- Improved workspace recovery when another application locks a file, a save is interrupted or
  metadata changes during a write. Model history is committed before garbage collection removes geometry.
- Added reviewed upgrades for the stable launcher and reversible quarantine of older managed engines.
- Added an offline comparison for the CLI and Python workflows. Agent search understands additional
  engineering terms and common German, French and Ukrainian queries.
- Fixed near-coincident sketch crossings and refined sampled contact checks for moving assemblies.
- Added `viewer.focus` for agent callouts, retrieval indicators for picks and notes, recovery
  for concurrent edits and an option to retry a failed model update with the preceding view intact.
- Added printer, material and process controls, layer-by-layer toolpath inspection and optional
  project saves with the posed STL, G-code, settings, checksums and available per-layer results.

- Added **Export** for STL and 3MF, plus **Slice** for local OrcaSlicer and PrusaSlicer previews.
  The viewer works with an entire assembly or one posed part. The MCP guide demonstrates STL
  export, reimport, local slicing and independent checks of the generated G-code.
- Added recoverable model deletion, a project Trash list and assembly part removal as a new
  revision. Saved versions retain their original identities and source files stay unchanged.

- Results changed: meta.doctor reference comparisons now omit the machine-dependent summary.
  CLI, Python and MCP responses still report the full environment.

- Added local CAD operations through Python, CLI, MCP and pipelines with versioned models and JSON reports.
- Added rigid assembly mates, poses, mass breakdowns, interference and experimental motion sweeps.
- Added sourced standard dimensions, metric holes and threads, printer clearances and tolerance stack-ups.
- Added analytic section, beam, column and torsion calculations and experimental plate estimates.
- Published a browser prototype with sample meshes, measurements, comparisons and 26 view cube directions.
- Added offline agent guidance and optional project instructions through `cadforai docs` and `cadforai init`.
- Added the local `cadforai view` service, offline WebGL interface and desktop launcher for real CAD files.
  The viewer measures faces and sections on source geometry, compares revisions and replays assembly poses.
- Added browser project creation and switching, local recent projects with thumbnails, theme and shortcut
  preferences, and viewport PNG export. Switching invalidates old tabs and unused links on the same service.
- Added a standalone project picker, filtered folder browsing, preview-to-project copying and unsaved note
  protection. The five-part gearbox has three drilled knuckles and a captive pin. Dense assembly checks now
  narrow the distance search and reuse stationary geometry.
- Added face search, selection filters, isolated parts, assembly position fields, section caps, click-to-focus,
  model references, measurement labels, workspace activity and projected notes and findings.
- Added signed inspection finding picks, pose-aware dimensions and WebGL recovery. Live revisions
  retain compatible viewing settings. The viewer bounds upload and display storage, cancels
  abandoned read requests and protects damaged project records during folder changes.
- Added a Windows installer target, an offline kit builder, verified engine activation, native recent projects
  and recovery after a failed renderer or engine process.
- Added `viewer.selection` and `viewer.notes` for signed local handoffs, including a version and pose.
- Added project following for local AI clients, per-request execution restrictions and `cadforai connect`.
  Settings previews are read-only. Supported clients also offer reviewed changes, backups and recovery.
- Added searchable public documentation, a complete AI reference, reproducible CLI benchmarks,
  22 executable recipes and regression checks for the viewer's compact and desktop layouts.

This is a source checkout. No release tag or package publication is implied.
