# Extension interfaces

These interfaces have examples and acceptance conditions. A provider must implement them before use. See [writing plugins](writing-plugins.md).

- [`arch.opening`](../ops/arch.opening.md) — Cut a door or window opening through a wall.
- [`arch.scale_for_print`](../ops/arch.scale_for_print.md) — Scale a building model for printing and thicken walls that end up too thin.
- [`arch.slab`](../ops/arch.slab.md) — A floor or roof slab from its plan outline.
- [`arch.stair`](../ops/arch.stair.md) — A straight stair flight with equal risers no higher than a maximum.
- [`arch.wall`](../ops/arch.wall.md) — A wall along a centre-line polyline, mitred at the corners.
- [`asset.lod`](../ops/asset.lod.md) — Levels of detail of a surface: one decimated copy per triangle ratio, with its deviation.
- [`asset.materials`](../ops/asset.materials.md) — Assign named materials to label groups (faces) of a surface.
- [`asset.texture_bake`](../ops/asset.texture_bake.md) — Bake the colours of a source model into a texture on the target's UVs.
- [`asset.uv_unwrap`](../ops/asset.uv_unwrap.md) — Unwrap a surface into UV islands with bounded stretch.
- [`cam.contour`](../ops/cam.contour.md) — Contour toolpath along the outline of a part, offset by the tool radius.
- [`cam.drill`](../ops/cam.drill.md) — Drilling cycles for holes, one per hole; through holes drilled past the exit by the tip.
- [`cam.face`](../ops/cam.face.md) — Facing toolpath over the top face of a part: parallel passes at a stepover.
- [`cam.pocket`](../ops/cam.pocket.md) — Pocket toolpath clearing the region of one face down to a depth.
- [`cam.post`](../ops/cam.post.md) — Post-process a CNC toolpath into G-code for a controller.
- [`cam.read`](../ops/cam.read.md) — Read CNC G-code into a toolpath with lengths and machining time.
- [`check.casting`](../ops/check.casting.md) — Metal casting check: hot spots (sections that solidify last), the thinnest wall, draft.
- [`check.cnc5`](../ops/check.cnc5.md) — 5-axis milling access: surface no tool direction within tilt_max_deg reaches.
- [`check.dmls`](../ops/check.dmls.md) — Metal powder-bed (DMLS/SLM) check: overhangs, unsupported down-skin, thin walls.
- [`check.mjf`](../ops/check.mjf.md) — Multi Jet Fusion print check: trapped powder, the thinnest wall and escape holes.
- [`check.thermoform`](../ops/check.thermoform.md) — Vacuum-forming check: areal draw ratio against the blank and the thinnest formed wall.
- [`check.turning`](../ops/check.turning.md) — Lathe check: is it a solid of revolution about the axis, its stock diameter, undercuts.
- [`check.weld`](../ops/check.weld.md) — Weld preparation check: root gaps of the listed welds and torch access.
- [`ecad.board_outline`](../ops/ecad.board_outline.md) — Board outline and holes of a KiCad or IDF board file as a sketch.
- [`flatten.surface`](../ops/flatten.surface.md) — Flatten faces into a 2D pattern with the strain it needs.
- [`frame.member`](../ops/frame.member.md) — A structural member swept along a path, with its mass and end cut angles.
- [`io.ifc`](../ops/io.ifc.md) — Read an IFC building model: one assembly part per element, placed per storey.
- [`io.usd`](../ops/io.usd.md) — Read a USD stage (usda, usdc, usdz): a surface, or an assembly of its prims.
- [`mold.split`](../ops/mold.split.md) — Split a mould block into core and cavity around a part along the pull direction.
- [`nest.rect`](../ops/nest.rect.md) — Nest parts by their bounding rectangles on sheets (guillotine or shelf packing).
- [`nest.true_shape`](../ops/nest.true_shape.md) — Nest parts by their true outlines on sheets, trying several rotations.
- [`route.pipe`](../ops/route.pipe.md) — A pipe along a polyline with circular bends at the corners.
- [`scan.register`](../ops/scan.register.md) — Register a point cloud to a model with a rigid transform (initial alignment, then ICP).
- [`sheet.form_tool`](../ops/sheet.form_tool.md) — Press a forming tool (dimple, louver, emboss) into a sheet face at positions (planned).
- [`sheet.jog`](../ops/sheet.jog.md) — Offset a strip of a sheet by two opposite bends (a Z step) along a line (planned).
- [`sheet.miter`](../ops/sheet.miter.md) — Cut the corner of a flange at an angle so neighbouring flanges meet (planned).
- [`view.heatmap`](../ops/view.heatmap.md) — Picture per-point values over a model as text shades (thickness, deviation).
