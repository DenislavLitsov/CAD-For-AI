# CAD tools by task

Check local availability with `cadforai ops --all --format json`. Each linked page lists inputs, units, output metrics, examples and limitations. Stability describes the software contract. Review the method and accuracy before using a result.

**271 implemented operations**.

## io

File exchange · 5 operations

- [`io.ifc`](ops/io.ifc.md) (stable) — Read physical IFC elements into a placed assembly with storey names.
- [`io.info`](ops/io.info.md) (stable) — What a model file holds from its header and a quick scan: format, unit, counts.
- [`io.read`](ops/io.read.md) (stable) — Read a model file or inline content (units, names, tags, intents restored).
- [`io.usd`](ops/io.usd.md) (stable) — Read a USD scene as a labelled millimetre surface.
- [`io.write`](ops/io.write.md) (stable) — Write a model to a file (format from the extension); names, tags and intents persist.

## model

Model inspection, names, intent · 11 operations

- [`model.align`](ops/model.align.md) (stable) — Turn a model so that one face lies on the bed (or on xy, yz or xz), facing outward.
- [`model.convert`](ops/model.convert.md) (stable) — Tessellate a B-rep into a labelled mesh or rebuild a mesh as a B-rep, measuring the loss.
- [`model.diff`](ops/model.diff.md) (stable) — What changed from model a to model b: volume, area, size; faces added, removed, moved.
- [`model.edges`](ops/model.edges.md) (stable) — The named edges of a model: ref, type, length, radius, convexity and dihedral angle.
- [`model.faces`](ops/model.faces.md) (stable) — The named faces of a model: ref, type, area, centroid, normal or axis, radius.
- [`model.history`](ops/model.history.md) (stable) — The stored versions of a workspace model, oldest first: version, hash, kind, op, result.
- [`model.info`](ops/model.info.md) (stable) — What a model is: kind, name, version, hash, provenance, lineage, tags, intents and names.
- [`model.intent`](ops/model.intent.md) (stable) — Add a typed design intent (clearance, load, min_wall, ...) to a model.
- [`model.script`](ops/model.script.md) (stable) — Run a design script (build123d, CadQuery, manifold3d) into named models with intents.
- [`model.tag`](ops/model.tag.md) (stable) — Store a tag for the entities a selector matches; it stays on them in later versions.
- [`model.transform`](ops/model.transform.md) (stable) — Move, rotate, scale or mirror a model of any kind; names, tags and intents are kept.

## sketch

2D sketching and constraints · 14 operations

- [`sketch.boolean`](ops/sketch.boolean.md) (stable) — Union, difference (a minus b) or intersection of two sketches' profiles on one plane.
- [`sketch.circle`](ops/sketch.circle.md) (stable) — A circle; edge key c.
- [`sketch.create`](ops/sketch.create.md) (stable) — Solve a constrained 2D sketch: entities, constraints, named dimensions.
- [`sketch.fillet`](ops/sketch.fillet.md) (stable) — Round the corners of closed profiles with tangent arcs of one radius.
- [`sketch.from_image`](ops/sketch.from_image.md) (stable) — Trace the dark shapes of a raster image into closed outlines (polylines).
- [`sketch.from_section`](ops/sketch.from_section.md) (stable) — The section of a solid by a plane, as a sketch on that plane (true arcs from B-rep).
- [`sketch.info`](ops/sketch.info.md) (stable) — Area, loops, open ends, crossings, narrowest feature and solve state of a sketch.
- [`sketch.offset`](ops/sketch.offset.md) (stable) — Grow (distance_mm > 0) or shrink (< 0) the closed profiles of a sketch, keeping true arcs.
- [`sketch.path`](ops/sketch.path.md) (stable) — A sketch from SVG path data in mm (M L H V C S Q T A Z, absolute and relative).
- [`sketch.polygon`](ops/sketch.polygon.md) (stable) — A polygon (or an open polyline) through points; sides e0 .. e(n-1); either orientation.
- [`sketch.rect`](ops/sketch.rect.md) (stable) — A rectangle (optionally with rounded corners); edge keys n e s w, corner arcs ne nw se sw.
- [`sketch.slot`](ops/sketch.slot.md) (stable) — A slot (two half circles joined by straight sides); edge keys s0 a0 s1 a1.
- [`sketch.spline_fit`](ops/sketch.spline_fit.md) (stable) — Fit a smooth spline through measured or digitised points, within a tolerance.
- [`sketch.text`](ops/sketch.text.md) (stable) — Text as closed outlines (centred on the origin) [brep].

## part

Exact parametric solids · 22 operations

- [`part.boolean`](ops/part.boolean.md) (stable) — Union, cut or intersection of exact solids; every operand's face names carry over.
- [`part.chamfer`](ops/part.chamfer.md) (stable) — Bevel edges of a B-rep by equal distances, two distances, or a distance and an angle.
- [`part.defeature`](ops/part.defeature.md) (stable) — Remove feature faces (blends, chamfers, holes, bosses); the neighbours close the gap.
- [`part.draft`](ops/part.draft.md) (stable) — Tilt faces by a draft angle about a neutral plane so the part releases along pull.
- [`part.extrude`](ops/part.extrude.md) (stable) — Extrude a sketch's closed profiles along its normal into an exact solid.
- [`part.fillet`](ops/part.fillet.md) (stable) — Round edges of a B-rep with a constant radius.
- [`part.heal`](ops/part.heal.md) (stable) — Sew loose faces into closed solids and fix B-rep defects (ShapeFix) within a tolerance.
- [`part.hole`](ops/part.hole.md) (stable) — Drill holes into a planar face at face-frame positions, by diameter or by screw size.
- [`part.loft`](ops/part.loft.md) (stable) — Loft a solid through one closed profile per sketch, in the order given.
- [`part.mirror`](ops/part.mirror.md) (stable) — Mirror a solid about a plane; with keep_original the image is united with it.
- [`part.move_face`](ops/part.move_face.md) (stable) — Move a planar face along its normal and let the neighbours follow.
- [`part.offset`](ops/part.offset.md) (stable) — Grow (positive) or shrink (negative) a solid by a constant distance normal to its faces.
- [`part.pattern`](ops/part.pattern.md) (stable) — Cut (or add) copies of a tool body placed by a linear or polar pattern, in one boolean.
- [`part.primitive`](ops/part.primitive.md) (stable) — An exact box, cylinder, sphere, cone or torus with named faces.
- [`part.revolve`](ops/part.revolve.md) (stable) — Revolve the closed profiles of a sketch about an axis into an exact solid.
- [`part.shell`](ops/part.shell.md) (stable) — Hollow a solid to walls of constant thickness, opening the given faces.
- [`part.split`](ops/part.split.md) (stable) — Split a solid by a plane; above is the side the plane's normal points to.
- [`part.surface_fill`](ops/part.surface_fill.md) (stable) — Fill a closed boundary of edges with a smooth surface patch.
- [`part.sweep`](ops/part.sweep.md) (stable) — Sweep the closed profiles of a sketch along a path into an exact solid.
- [`part.thicken`](ops/part.thicken.md) (stable) — Thicken a face or open shell into a solid of constant thickness.
- [`part.thread`](ops/part.thread.md) (stable) — Thread a hole wall or a round boss with a cosmetic record or a modelled helical groove.
- [`part.variable_fillet`](ops/part.variable_fillet.md) (stable) — Round an edge with a radius that varies along it.

## sheet

Sheet metal · 8 operations

- [`sheet.base`](ops/sheet.base.md) (stable) — A flat sheet-metal part: the sketch's closed profiles as the reference face of a sheet.
- [`sheet.flange`](ops/sheet.flange.md) (stable) — Bend a wall off free straight edges of a sheet-metal part.
- [`sheet.form_tool`](ops/sheet.form_tool.md) (stable) — Press a forming tool (dimple, louver, emboss) into a sheet face at positions.
- [`sheet.from_solid`](ops/sheet.from_solid.md) (stable) — Recognise a constant-thickness solid as a sheet-metal part (reference shell + thickness).
- [`sheet.hem`](ops/sheet.hem.md) (stable) — Hem free straight edges of a sheet part: flat, open, teardrop or rolled.
- [`sheet.jog`](ops/sheet.jog.md) (stable) — Offset a strip of a sheet by two opposite bends (a Z step) along a line.
- [`sheet.miter`](ops/sheet.miter.md) (stable) — Cut the corner of a flange at an angle so neighbouring flanges meet.
- [`sheet.unfold`](ops/sheet.unfold.md) (stable) — Develop a sheet part into its flat blank: CUT outline, bend lines and the bend table.

## draw

2D drawings, DXF/SVG for laser/CNC · 8 operations

- [`draw.auto_dims`](ops/draw.auto_dims.md) (stable) — Dimension a plate, its through holes and corner radii from its B-rep.
- [`draw.dims`](ops/draw.dims.md) (stable) — Dimension a drawing: overall sizes per view, hole diameters, hole distances (layer DIM).
- [`draw.gdt`](ops/draw.gdt.md) (stable) — Add face-referenced geometric tolerance frames to a drawing.
- [`draw.kerf`](ops/draw.kerf.md) (stable) — Kerf-compensate a cut layer: outlines out, holes in by kerf_mm / 2, round corners.
- [`draw.pdf`](ops/draw.pdf.md) (stable) — Export a drawing to a single-page vector PDF.
- [`draw.section`](ops/draw.section.md) (stable) — A section of a solid: the cut outline (layer SECTION) and 45 deg hatching (HATCH).
- [`draw.sheet`](ops/draw.sheet.md) (stable) — Place a technical drawing on a landscape ISO A sheet with a title block.
- [`draw.views`](ops/draw.views.md) (stable) — Views of a solid with visible and hidden edges, laid out in first-angle projection.

## mesh

Meshes, surfaces, repair, assets · 17 operations

- [`mesh.bodies`](ops/mesh.bodies.md) (stable) — List a mesh's bodies, split them into models, keep the largest or drop small ones.
- [`mesh.boolean`](ops/mesh.boolean.md) (stable) — Union, cut or intersect meshes; the labels and names of every operand survive.
- [`mesh.boolean_exact`](ops/mesh.boolean_exact.md) (stable) — Union, cut or intersect meshes in exact rational arithmetic.
- [`mesh.decimate`](ops/mesh.decimate.md) (stable) — Reduce triangles within a tolerance or to a target count; reports the Hausdorff distance.
- [`mesh.extrude`](ops/mesh.extrude.md) (stable) — Extrude a closed sketch or flat profile along its plane normal into a labelled mesh.
- [`mesh.hollow`](ops/mesh.hollow.md) (stable) — Hollow a closed mesh to a uniform wall; the outside stays exact, open faces open up.
- [`mesh.hull`](ops/mesh.hull.md) (stable) — The convex hull of meshes and points; the result is one face <feature>.surface.
- [`mesh.minkowski`](ops/mesh.minkowski.md) (stable) — The Minkowski sum of two meshes (every point of a plus every point of b).
- [`mesh.offset`](ops/mesh.offset.md) (stable) — Grow (distance > 0) or shrink (distance < 0) a closed mesh; outward edges become rounds.
- [`mesh.pattern`](ops/mesh.pattern.md) (stable) — Linear or polar copies of a mesh, united into one model.
- [`mesh.primitive`](ops/mesh.primitive.md) (stable) — A labelled mesh box, cylinder, sphere, cone, torus or capsule.
- [`mesh.remesh`](ops/mesh.remesh.md) (stable) — Split a mesh's edges until none is longer than edge_mm (shape, labels and channels kept).
- [`mesh.repair`](ops/mesh.repair.md) (stable) — Repair a surface into a closed mesh: weld, drop duplicates, fill holes, orient.
- [`mesh.retopology`](ops/mesh.retopology.md) (stable) — Rebuild a mesh with even, feature-aligned triangles or quads of about edge_mm.
- [`mesh.revolve`](ops/mesh.revolve.md) (stable) — Revolve a closed sketch or flat profile about its v axis into a labelled mesh.
- [`mesh.smooth`](ops/mesh.smooth.md) (stable) — Smooth a mesh with Taubin's filter or along its vertex normals; kept faces stay put.
- [`mesh.split`](ops/mesh.split.md) (stable) — Cut a mesh by a plane into above and below, or by a cutter mesh into inside and outside.

## sdf

Implicit/organic · 3 operations

- [`sdf.from_mesh_blend`](ops/sdf.from_mesh_blend.md) (stable) — Turn a closed mesh into a signed distance field and round its edges by blend_mm.
- [`sdf.lattice`](ops/sdf.lattice.md) (stable) — Fill a closed mesh with a TPMS lattice (gyroid, Schwarz P, diamond) inside a solid skin.
- [`sdf.sculpt`](ops/sdf.sculpt.md) (stable) — Sculpt an organic solid from signed-distance parts blended like clay, named per part.

## gen

Part generators · 7 operations

- [`gen.bracket`](ops/gen.bracket.md) (stable) — L, T or corner bracket with screw holes and an inner fillet (exact B-rep).
- [`gen.cable_clip`](ops/gen.cable_clip.md) (stable) — A snap-in clip that holds a round cable.
- [`gen.enclosure`](ops/gen.enclosure.md) (stable) — Box and lid around an inner space: screwed (corner posts), snapped (bead) or sliding lid.
- [`gen.grid_bin`](ops/gen.grid_bin.md) (stable) — A storage bin sized in grid units for a modular base plate.
- [`gen.hinge_box`](ops/gen.hinge_box.md) (stable) — A print-in-place box whose lid turns on a print.pip_hinge.
- [`gen.knob`](ops/gen.knob.md) (stable) — A knob for a round shaft, plain, knurled or fluted.
- [`gen.vessel`](ops/gen.vessel.md) (stable) — Open-top vessel from a wall centre radius r(theta, z); equally wide wall on every layer.

## print

FDM design and prep · 11 operations

- [`print.arrange`](ops/print.arrange.md) (stable) — Pack models onto build plates (shelf packing, largest first); one assembly per plate.
- [`print.fit_gauge`](ops/print.fit_gauge.md) (stable) — A fit gauge: one labelled print-in-place sample per clearance, smallest first.
- [`print.orient`](ops/print.orient.md) (stable) — Rank print orientations: overhang, support volume, height, bed contact and islands.
- [`print.pip_hinge`](ops/print.pip_hinge.md) (stable) — Print-in-place hinge: 45 deg pins, stop, zones.
- [`print.pip_swivel`](ops/print.pip_swivel.md) (stable) — Print-in-place swivel: a headed pin of part b in a ring of part a; b turns about z.
- [`print.place`](ops/print.place.md) (stable) — Place a model on the bed: turn about z, centre its footprint, lowest point to z = 0.
- [`print.plate`](ops/print.plate.md) (stable) — Prepare an editable print bed and check spacing, overlap, edge margin and build height.
- [`print.relieve_first_layer`](ops/print.relieve_first_layer.md) (stable) — Pull the lowest layers in (a stepped chamfer) so parts and holes do not fuse on the bed.
- [`print.split_for_bed`](ops/print.split_for_bed.md) (stable) — Cut a model too large for the bed into pieces that fit, with glue joints.
- [`print.support_blocker`](ops/print.support_blocker.md) (stable) — A slicer modifier zone where no support may be generated.
- [`print.zones`](ops/print.zones.md) (stable) — Solid-print zones for the slicer: from solid_zone intents, tags or check.fdm sparse cores.

## asm

Assemblies and kinematics · 10 operations

- [`asm.add_joint`](ops/asm.add_joint.md) (stable) — Attach a free child with a cylindrical, ball or planar joint.
- [`asm.bom`](ops/asm.bom.md) (stable) — List each assembly part with its material, mass and specification.
- [`asm.cam_follower`](ops/asm.cam_follower.md) (stable) — Sample lift and pressure angle over one revolution of a cam.
- [`asm.create`](ops/asm.create.md) (stable) — Assemble named parts with fixed, rotating, sliding or multi-axis joints.
- [`asm.interference`](ops/asm.interference.md) (stable) — Check interference between assembly parts at a pose.
- [`asm.mate`](ops/asm.mate.md) (stable) — Align two part features once at home. Return a new assembly.
- [`asm.pose`](ops/asm.pose.md) (stable) — Move assembly joints and report each part's placement.
- [`asm.solve`](ops/asm.solve.md) (stable) — Solve the joint angles of a closed linkage.
- [`asm.sweep`](ops/asm.sweep.md) (stable) — Find the smallest gap over a joint range or a path of assembly poses.
- [`asm.velocity`](ops/asm.velocity.md) (stable) — Find a point's instantaneous velocity for one moving joint at home.

## calc

Analytic calculators · 17 operations

- [`calc.beam`](ops/calc.beam.md) (stable) — Compute elastic beam bending, shear and slope with small deflections.
- [`calc.bearing_life`](ops/calc.bearing_life.md) (stable) — Estimate the basic L10 rating life of a rolling bearing.
- [`calc.bend_allowance`](ops/calc.bend_allowance.md) (stable) — Calculate bend allowance and outside deduction for one sheet-metal bend.
- [`calc.bolt`](ops/calc.bolt.md) (stable) — Estimate metric bolt preload and axial proof utilisation with T = K F d.
- [`calc.column`](ops/calc.column.md) (stable) — Estimate ideal concentric buckling load with the Johnson-Euler transition.
- [`calc.expr`](ops/calc.expr.md) (stable) — Evaluate a bounded formula with unit literals, names and math functions.
- [`calc.fatigue`](ops/calc.fatigue.md) (stable) — Estimate a fatigue safety factor from alternating and mean stresses.
- [`calc.gear_pair`](ops/calc.gear_pair.md) (stable) — Estimate unshifted full-depth spur gear geometry and optional tooth stress.
- [`calc.pin`](ops/calc.pin.md) (stable) — Estimate shear and bearing stress on a loaded pin.
- [`calc.plate`](ops/calc.plate.md) (stable) — Estimate small deflections and bending stress under uniform plate pressure.
- [`calc.press_fit`](ops/calc.press_fit.md) (stable) — Calculate elastic press-fit pressure and separate axial and torque limits.
- [`calc.section`](ops/calc.section.md) (stable) — Get centroid, area and bending properties of a sharp-cornered section.
- [`calc.snap_fit`](ops/calc.snap_fit.md) (stable) — Estimate snap-fit travel and sliding forces for a constant rectangular arm.
- [`calc.spring`](ops/calc.spring.md) (stable) — Estimate linear rate and Wahl-corrected shear for a compression spring.
- [`calc.thermal_expansion`](ops/calc.thermal_expansion.md) (stable) — Compute free linear expansion or contraction using a constant coefficient.
- [`calc.torsion`](ops/calc.torsion.md) (stable) — Calculate torsional stress and twist for a uniform bar with free warping.
- [`calc.weld`](ops/calc.weld.md) (stable) — Calculate the throat and mean shear stress of a straight weld.

## std

Standard parts · 21 operations

- [`std.bearing`](ops/std.bearing.md) (stable) — Build a deep-groove bearing envelope and look up its catalogue mass and load ratings.
- [`std.extrusion`](ops/std.extrusion.md) (stable) — Extrude a standard profile and report section properties.
- [`std.gear`](ops/std.gear.md) (stable) — Extrude a spur gear or matching rack with ideal flanks and sharp roots.
- [`std.gear_bevel`](ops/std.gear_bevel.md) (stable) — Make one bevel gear for a specified shaft angle and mating gear.
- [`std.gear_helical`](ops/std.gear_helical.md) (stable) — Make a helical gear from its normal module and helix angle.
- [`std.hole_spec`](ops/std.hole_spec.md) (stable) — Look up a metric screw hole or insert pocket.
- [`std.key`](ops/std.key.md) (stable) — Select and model a parallel key for a shaft.
- [`std.lookup`](ops/std.lookup.md) (stable) — Get sourced dimensions or properties without constructing a model.
- [`std.nut`](ops/std.nut.md) (stable) — Make a sharp-corner hex nut with a cosmetic nominal bore on +Z.
- [`std.oring_groove`](ops/std.oring_groove.md) (stable) — Size an O-ring groove or calculate squeeze at a specified depth.
- [`std.pin`](ops/std.pin.md) (stable) — Make a standard cylindrical locating pin.
- [`std.pulley`](ops/std.pulley.md) (stable) — Make a synchronous belt pulley with a round bore.
- [`std.retaining_ring`](ops/std.retaining_ring.md) (stable) — Make a retaining ring and return the shaft groove dimensions.
- [`std.screw`](ops/std.screw.md) (stable) — Make a metric screw with its tip at z=0 and head along +Z.
- [`std.spring`](ops/std.spring.md) (stable) — Make a free or compressed spring along +Z. Use calc.spring for rate and load.
- [`std.sprocket`](ops/std.sprocket.md) (stable) — Make a roller-chain sprocket from a chain designation.
- [`std.thread`](ops/std.thread.md) (stable) — Make a metric thread or bore cutter along +Z and return diameters and signed lead.
- [`std.trapezoidal`](ops/std.trapezoidal.md) (stable) — Make a metric trapezoidal external thread.
- [`std.unc`](ops/std.unc.md) (stable) — Make a Unified National Coarse thread and report the dimensions in mm.
- [`std.washer`](ops/std.washer.md) (stable) — Make a normal-series metric washer on +Z with its flat bottom at z=0.
- [`std.worm`](ops/std.worm.md) (stable) — Calculate the lead and reduction ratio of a worm and wheel.

## fit

Fits and tolerances · 6 operations

- [`fit.check`](ops/fit.check.md) (stable) — Check two cylindrical diameters against an ISO 286 fit.
- [`fit.gdt_stack`](ops/fit.gdt_stack.md) (stable) — Combine dimensional and geometric tolerances in a linear stack.
- [`fit.iso286`](ops/fit.iso286.md) (stable) — Compute ISO 286 size limits and clearance. Negative clearance means interference.
- [`fit.print_clearance`](ops/fit.print_clearance.md) (stable) — Read the printer's signed clearance for a joint. Calibrate with print.fit_gauge.
- [`fit.stackup`](ops/fit.stackup.md) (stable) — Stack independent toleranced dimensions or measure dimension intents.
- [`fit.suggest`](ops/fit.suggest.md) (stable) — List candidate ISO fits and signed gaps. Check loads and temperature separately.

## measure

Measurement · 24 operations

- [`measure.angle`](ops/measure.angle.md) (stable) — Angle between faces, edges, axes, planes and directions (exact normals, never raw facets).
- [`measure.area`](ops/measure.area.md) (stable) — Area of faces, bodies or closed sketch profiles, and of their shadow along a direction.
- [`measure.bbox`](ops/measure.bbox.md) (stable) — Axis-aligned bounding box of any model, and an oriented box (best over hull directions).
- [`measure.capacity`](ops/measure.capacity.md) (stable) — Liquid an open container holds when filled from above until it spills.
- [`measure.clearance`](ops/measure.clearance.md) (stable) — Smallest gap and interference volume between two entities, parts or models.
- [`measure.curvature`](ops/measure.curvature.md) (stable) — Principal, mean and Gaussian curvature of faces; the tightest convex and concave radii.
- [`measure.deviation`](ops/measure.deviation.md) (stable) — Hausdorff and signed deviation of b from a: models, scans or 2D outlines.
- [`measure.distance`](ops/measure.distance.md) (stable) — Minimum or maximum distance between entities, models, assembly parts or sketch entities.
- [`measure.draft`](ops/measure.draft.md) (stable) — Draft angle of every face against a pull direction, with area buckets.
- [`measure.features`](ops/measure.features.md) (stable) — Recognise holes, fillets, chamfers, pockets, bosses, ribs and slots with their sizes.
- [`measure.gdt`](ops/measure.gdt.md) (stable) — Measure flatness, parallelism or cylindrical position against a tolerance frame.
- [`measure.length`](ops/measure.length.md) (stable) — Length of edges and curves; perimeter, outer and hole boundaries of faces and profiles.
- [`measure.mass`](ops/measure.mass.md) (stable) — Mass, centre of mass, inertia tensor and principal axes from a material or a density.
- [`measure.point`](ops/measure.point.md) (stable) — Whether a point is inside a solid, its distance to the surface and the nearest point.
- [`measure.radius`](ops/measure.radius.md) (stable) — Radius, diameter, centre and axis of a round face, circular edge or sketch arc.
- [`measure.ray`](ops/measure.ray.md) (stable) — Every surface a ray crosses within max_mm: distance, point, face and normal per hit.
- [`measure.section`](ops/measure.section.md) (stable) — Planar section of a solid: area, perimeter, centroid, second moments, width, flat model.
- [`measure.silhouette`](ops/measure.silhouette.md) (stable) — The outline of a solid seen from a standard view (size, area, loops) as a sketch.
- [`measure.stability`](ops/measure.stability.md) (stable) — Whether a part or assembly stands on a flat floor, and the tilt that tips it over.
- [`measure.summary`](ops/measure.summary.md) (stable) — The first look at any model: kind, units, size, volume, area, bodies, genus and validity.
- [`measure.symmetry`](ops/measure.symmetry.md) (stable) — Mirror planes and rotation axes of a solid, scored by the distance to its mirror image.
- [`measure.thickness`](ops/measure.thickness.md) (stable) — Local wall or gap thickness and the thinnest places.
- [`measure.topology`](ops/measure.topology.md) (stable) — Topology counts of a solid or surface: bodies, shells, genus, voids, open edges, faces.
- [`measure.volume`](ops/measure.volume.md) (stable) — Enclosed volume of a solid and of each body (exact on B-reps, polygon-exact on meshes).

## check

Manufacturing checks · 18 operations

- [`check.casting`](ops/check.casting.md) (stable) — Metal casting check: hot spots (last to solidify), the thinnest wall, draft, undercuts.
- [`check.cnc`](ops/check.cnc.md) (stable) — Can it be milled on 3 axes? Access per setup, inner radii, pockets, walls, holes.
- [`check.cnc5`](ops/check.cnc5.md) (stable) — 5-axis milling access: surface no tool direction within tilt_max_deg reaches.
- [`check.dmls`](ops/check.dmls.md) (stable) — Metal powder-bed (DMLS/SLM) check: overhang, unsupported down-skin, walls, trapped powder.
- [`check.fdm`](ops/check.fdm.md) (stable) — Will it print on FDM? Overhangs, islands, thin walls, necks, gaps, bed fit.
- [`check.intent`](ops/check.intent.md) (stable) — Check every design intent of a model through the ops it compiles to.
- [`check.laser`](ops/check.laser.md) (stable) — Check laser-cut contours, web spacing, kerf and estimated cutting time.
- [`check.mjf`](ops/check.mjf.md) (stable) — Multi Jet Fusion print check: trapped powder, the thinnest wall and escape holes.
- [`check.molding`](ops/check.molding.md) (stable) — Can it be injection moulded? Draft, undercuts, walls, thick zones, sharp corners.
- [`check.regress`](ops/check.regress.md) (stable) — Re-run the regression cases of checks.cadforai.json; near the limit fails by default.
- [`check.rules`](ops/check.rules.md) (stable) — Run a rule pack (data/rules/<pack>.json) against a model: one check per rule.
- [`check.sheet`](ops/check.sheet.md) (stable) — Check sheet bends, straight legs, hole spacing and unrelieved fold ends.
- [`check.sla`](ops/check.sla.md) (stable) — Resin print check: islands, suction cups, trapped resin, drain holes, walls, peel area.
- [`check.sls`](ops/check.sls.md) (stable) — Powder-bed print check: trapped powder, escape holes, walls, clearance, thick sections.
- [`check.solid`](ops/check.solid.md) (stable) — Is it a valid solid? Holes, non-manifold edges, duplicates, crossings and slivers.
- [`check.thermoform`](ops/check.thermoform.md) (stable) — Vacuum-forming check: areal draw ratio against the blank and the thinnest formed wall.
- [`check.turning`](ops/check.turning.md) (stable) — Lathe check: is it a solid of revolution about the axis, its stock diameter, undercuts.
- [`check.weld`](ops/check.weld.md) (stable) — Weld preparation check: root gaps of the listed welds and torch access.

## slice

Slicing · 3 operations

- [`slice.config`](ops/slice.config.md) (stable) — Effective slicer settings: presets, profiles and overrides merged, each with its source.
- [`slice.detect`](ops/slice.detect.md) (stable) — Find the slicers: executable path, version from a probe slice header, capabilities.
- [`slice.run`](ops/slice.run.md) (stable) — Slice models on one plate with OrcaSlicer or PrusaSlicer; guard and compare the G-code.

## gcode

As-printed twin · 12 operations

- [`gcode.bridges`](ops/gcode.bridges.md) (stable) — Stretches of bead laid over nothing (bridges and cantilevers), per layer.
- [`gcode.compare`](ops/gcode.compare.md) (stable) — Compare two slices: time, travel, filament, solid fill per layer and seams.
- [`gcode.coverage`](ops/gcode.coverage.md) (stable) — Per-zone fill, line direction along the load and bare spots of the printed beads.
- [`gcode.fill`](ops/gcode.fill.md) (stable) — Per-layer extruded volume against the model's sections; low layers with reasons.
- [`gcode.gaps`](ops/gcode.gaps.md) (stable) — Bead gaps between the model's parts per layer, at widths from the extruded volume.
- [`gcode.read`](ops/gcode.read.md) (stable) — Read FDM G-code into a toolpath model: moves, volumes, widths, layers.
- [`gcode.register`](ops/gcode.register.md) (stable) — Register a toolpath on its model: plate offset, turn and wall residual.
- [`gcode.seams`](ops/gcode.seams.md) (stable) — Where the outer-wall loops start, counted per named face of the model.
- [`gcode.stats`](ops/gcode.stats.md) (stable) — Time, travel, retractions, z hops, layers and per-feature volume of a toolpath.
- [`gcode.thermal_history`](ops/gcode.thermal_history.md) (stable) — Layer times and reheating of a printed toolpath.
- [`gcode.twin`](ops/gcode.twin.md) (stable) — The as-printed twin: registration, per-layer fill, zone coverage, bead gaps and seams.
- [`gcode.voxelize`](ops/gcode.voxelize.md) (stable) — Voxels of the printed beads: occupancy, bead direction and layer per voxel.

## fe

Finite elements · 6 operations

- [`fe.buckling`](ops/fe.buckling.md) (stable) — Linear buckling load factors of a fixed, loaded solid.
- [`fe.modal`](ops/fe.modal.md) (stable) — Natural frequencies and mode shapes of a fixed solid.
- [`fe.positions`](ops/fe.positions.md) (stable) — Static FE of an assembly part at each pose of a joint.
- [`fe.tet_static`](ops/fe.tet_static.md) (stable) — Static stress and deflection on a tetrahedral mesh of the exact solid.
- [`fe.thermal`](ops/fe.thermal.md) (stable) — Steady heat conduction with fixed face temperatures and heat fluxes.
- [`fe.voxel_static`](ops/fe.voxel_static.md) (stable) — Estimate stress, deflection and safety factor on solid or printed voxels.

## design

Design exploration · 4 operations

- [`design.optimize`](ops/design.optimize.md) (stable) — Minimise an objective over several pipeline vars subject to constraints.
- [`design.run`](ops/design.run.md) (stable) — Run a pipeline of op steps (assertions, foreach, matrix, baseline).
- [`design.search`](ops/design.search.md) (stable) — Search a pipeline var: constraint boundary, minimum or maximum.
- [`design.sweep`](ops/design.sweep.md) (stable) — Run a pipeline at every grid point of its vars in parallel and tabulate metrics.

## report

Reports and regressions · 3 operations

- [`report.card`](ops/report.card.md) (stable) — Run every applicable check of a model in parallel: one verdict, missing evidence named.
- [`report.diff`](ops/report.diff.md) (stable) — Compare two stored results: changed metrics with deltas, verdict and check statuses.
- [`report.regress`](ops/report.regress.md) (stable) — Turn a stored result and assertions into a regression case in a checks file.

## view

Views (numbers first) · 3 operations

- [`view.ascii`](ops/view.ascii.md) (stable) — Picture a model as text: depth shades for solids, outlines for sketches and flats.
- [`view.heatmap`](ops/view.heatmap.md) (stable) — Picture per-point values over a model as text shades (thickness, deviation).
- [`view.render`](ops/view.render.md) (stable) — Render PNG pictures of a model; prefer view.ascii, which costs fewer tokens.

## meta

Meta and workspace · 3 operations

- [`meta.doctor`](ops/meta.doctor.md) (stable) — Report the environment: Python, kernels, extras, tools, CPUs, workspace and plugins.
- [`meta.units`](ops/meta.units.md) (stable) — Read a quantity such as '0.25 in' in its internal unit, or in the unit `to`.
- [`meta.validation`](ops/meta.validation.md) (stable) — Show how an op is validated: stability, tests, examples re-run against expectations.

## ws

Meta and workspace · 3 operations

- [`ws.gc`](ops/ws.gc.md) (stable) — Free disk space: evict old cache entries, then remove objects no kept version uses.
- [`ws.info`](ops/ws.info.md) (stable) — Describe the workspace: root, models, versions, stored results, cache size, running jobs.
- [`ws.models`](ops/ws.models.md) (stable) — List the stored model versions, optionally of one name or model kind.

## viewer

Meta and workspace · 4 operations

- [`viewer.focus`](ops/viewer.focus.md) (stable) — Show a pinned model, face, finding or measured distance in the local viewer.
- [`viewer.notes`](ops/viewer.notes.md) (stable) — Read or answer notes in the CAD_For_AI viewer for this workspace.
- [`viewer.selection`](ops/viewer.selection.md) (stable) — Read what the user selected in the CAD_For_AI viewer at the saved pose.
- [`viewer.views`](ops/viewer.views.md) (stable) — List saved camera views and assembly poses, or read a verified view by ID.

## cam

CAM, nesting · 6 operations

- [`cam.contour`](ops/cam.contour.md) (stable) — Contour toolpath along the outline of a part, offset by the tool radius.
- [`cam.drill`](ops/cam.drill.md) (stable) — Drilling cycles for holes, one per hole; through holes drilled past the exit by the tip.
- [`cam.face`](ops/cam.face.md) (stable) — Facing toolpath over the top face of a part: parallel passes at a stepover.
- [`cam.pocket`](ops/cam.pocket.md) (stable) — Pocket toolpath clearing the region of one face down to a depth.
- [`cam.post`](ops/cam.post.md) (stable) — Post-process a CNC toolpath into G-code for a controller.
- [`cam.read`](ops/cam.read.md) (stable) — Read CNC G-code into a toolpath with lengths and machining time.

## nest

CAM, nesting · 2 operations

- [`nest.rect`](ops/nest.rect.md) (stable) — Pack part footprints by bounding rectangles on rectangular stock.
- [`nest.true_shape`](ops/nest.true_shape.md) (stable) — Pack actual outlines onto sheets with rotation and clearance checks.

## arch

Architecture/BIM · 5 operations

- [`arch.opening`](ops/arch.opening.md) (stable) — Cut a door or window opening through a wall.
- [`arch.scale_for_print`](ops/arch.scale_for_print.md) (stable) — Scale a building model for printing and thicken walls that end up too thin.
- [`arch.slab`](ops/arch.slab.md) (stable) — A floor or roof slab from its plan outline.
- [`arch.stair`](ops/arch.stair.md) (stable) — A straight stair flight with equal risers no higher than a maximum.
- [`arch.wall`](ops/arch.wall.md) (stable) — A wall along a centre-line polyline, mitred at the corners.

## asset

Assets (rendering) · 4 operations

- [`asset.lod`](ops/asset.lod.md) (stable) — Levels of detail of a surface: one decimated copy per triangle ratio, with its deviation.
- [`asset.materials`](ops/asset.materials.md) (stable) — Assign named materials to label groups (faces) of a surface.
- [`asset.texture_bake`](ops/asset.texture_bake.md) (stable) — Bake the colours of a source model into a texture on the target's UVs.
- [`asset.uv_unwrap`](ops/asset.uv_unwrap.md) (stable) — Unwrap a surface into UV islands with bounded stretch.

## scan

Scans and reverse engineering · 1 operations

- [`scan.register`](ops/scan.register.md) (stable) — Register a point cloud to a model with a rigid transform (initial alignment, then ICP).

## frame

Structural frames, weldments · 1 operations

- [`frame.member`](ops/frame.member.md) (stable) — A structural member swept along a path, with its mass and end cut angles.

## route

Pipe, hose and cable routing · 1 operations

- [`route.pipe`](ops/route.pipe.md) (stable) — A pipe along a polyline with circular bends at the corners.

## mold

Mould tooling · 1 operations

- [`mold.split`](ops/mold.split.md) (stable) — Split a mould block into core and cavity around a part along the pull direction.

## flatten

Developable surfaces, packaging · 1 operations

- [`flatten.surface`](ops/flatten.surface.md) (stable) — Flatten faces into a 2D pattern with the strain it needs.

## opt

Optimisation · 2 operations

- [`opt.parameters`](ops/opt.parameters.md) (stable) — Minimise an objective of a pipeline over its variables.
- [`opt.topology`](ops/opt.topology.md) (stable) — Topology optimisation of a design space under loads at a target volume ratio.

## cost

Cost · 3 operations

- [`cost.cnc`](ops/cost.cnc.md) (stable) — Cost of a CNC job: setup plus machining time.
- [`cost.fdm`](ops/cost.fdm.md) (stable) — Cost of an FDM print: filament by mass plus printer time.
- [`cost.sheet`](ops/cost.sheet.md) (stable) — Cost of a sheet part: blank material by mass plus cut length.

## ecad

Electronics enclosures · 1 operations

- [`ecad.board_outline`](ops/ecad.board_outline.md) (stable) — Board outline and holes of a KiCad or IDF board file as a sketch.
