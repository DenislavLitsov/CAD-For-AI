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
- [`ecad.board_outline`](../ops/ecad.board_outline.md) — Board outline and holes of a KiCad or IDF board file as a sketch.
- [`frame.member`](../ops/frame.member.md) — A structural member swept along a path, with its mass and end cut angles.
- [`io.ifc`](../ops/io.ifc.md) — Read an IFC building model: one assembly part per element, placed per storey.
- [`io.usd`](../ops/io.usd.md) — Read a USD stage (usda, usdc, usdz): a surface, or an assembly of its prims.
- [`route.pipe`](../ops/route.pipe.md) — A pipe along a polyline with circular bends at the corners.
- [`scan.register`](../ops/scan.register.md) — Register a point cloud to a model with a rigid transform (initial alignment, then ICP).
- [`view.heatmap`](../ops/view.heatmap.md) — Picture per-point values over a model as text shades (thickness, deviation).
