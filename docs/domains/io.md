---
package: WP-io
tier: P0
---
# File exchange: reading and writing model files

Read common CAD and mesh files with `io.read`, write with `io.write`, peek without importing with `io.info`. Units
are converted at the edge (everything inside is mm); names, tags and intents survive the trip.

## Ops

```
io.read(path | content, format=None, encoding=text|base64, units=mm|cm|m|in|ft|None, as_kind=auto|mesh|surface|
        pointcloud|brep|sketch|flat|asm, heal=false, params={})
    -> kind format units_source scale_applied bodies faces tris points volume_mm3 area_mm2 bbox_min_mm bbox_max_mm
       watertight names restored healed helpers; models.out
io.write(model, path, format=None, units=mm|cm|m|in, tol_mm=0.01, angle_deg=2, binary=true, layers=None,
         sidecar=true, sheet=solid|shell)
    -> path format bytes tris faces entities units sidecar; files.out (+ files.sidecar)
io.info(path | content, format=None, encoding=text|base64)
    -> format bytes units_declared objects tris faces entities points version helpers
```

- `content` is the file inline (text, or base64 with `encoding=base64`) for clients without file access; base64
  sent as text gets a `retry`. Over `settings.max_inline_mb`: `E_TOO_LARGE`.
- The format comes from `format=`, else the extension (`io.write` warns `W_IO_FORMAT_MISMATCH` when they differ).
  `parts/bracket.step` is saved as model `bracket`.
- For assemblies, `bbox_min_mm` and `bbox_max_mm` bound the placed geometry at the saved
  home pose. Subtract the minimum from the maximum component by component to get X, Y and Z
  extents in millimetres. Check the reopened reference with `measure.summary` or
  `measure.bbox`. A temporary pose in the viewer can give a different size. Use
  `measure.bbox` with that pose to compare the same joint positions.
- `heal=true` sends a surface (or each surface part of an asm) through `mesh.repair` before `as_kind`; `healed` is
  true and `method`/`accuracy` are the repair's (a voxel rebuild warns `W_ESTIMATE`). `params`: OpenSCAD `-D`.
- `layers={"OLD": "NEW"}` renames DXF/SVG layers (`""` drops one; an unknown key is `E_PARAM_RANGE`).

## Formats

| Format | Read gives | Write | Units in the file |
|---|---|---|---|
| STL | mesh, or surface | mesh, brep (tessellated) | none |
| 3MF | mesh; several items -> asm | one object per part + `Metadata/cadforai.json` | `unit` |
| OBJ (+MTL), PLY, OFF | mesh or surface; PLY points -> pointcloud | mesh | none |
| glTF, GLB | mesh, UVs, colours, materials, textures | metres (root scale 0.001) | metres |
| XYZ, PTS | pointcloud | pointcloud | none |
| USD, USDA, USDC, USDZ `[usd]` | labelled surface | — | stage metres per unit |
| IFC2X3 and IFC4 `[ifc]` | [assembly with element placements](building-models.md#import-building-information) | — | project length assignment |
| STEP, IGES, BREP `[brep]` | brep; STEP assemblies -> asm | STEP AP214 with face names; IGES solids | header |
| DXF | sketch (one layer) or flat | R2000 lines, arcs, circles, polylines, text | `$INSUNITS` 1-24 |
| SVG | sketch or flat | `viewBox` = bounding box | width + viewBox |
| SCAD | mesh via OpenSCAD (`tool:openscad`) | - | mm |

STL and 3MF never import trimesh; 3MF needs no lxml. Plugins add formats with `@reader` / `@writer`.

## Read a USD scene

Install the `usd` extra and verify `cadforai doctor`. Run
`io.usd(path="assembly.usdz", save_as="stage")` for the node table or
use `io.read` for format-based discovery. Both use the local OpenUSD
bindings. Inspect `scale_applied` in mm per file unit, `up_axis`,
`closed` and `nodes` before using the geometry.

The importer applies [world transforms](https://openusd.org/23.02/api/class_usd_geom_xform_cache.html)
and turns Y-up stages into Z-up model coordinates. Choose a static sample
with `frame` in USD time codes or use the stage start. An unmarked stage uses the OpenUSD
centimetre fallback and warns. Verify the unit override against a known
dimension. A unit cube at 0.01 metres per unit should measure 10 mm on
each side with a volume of 1,000 mm³.

Visible polygon meshes, cubes, spheres, cones, cylinders, capsules and
planes are combined into one labelled surface. The node table identifies
the source paths. `volume_mm3` is the volume of the material in all closed
prims: what overlaps or is there twice counts once, and the node table gives
each prim by itself. A body whose faces point inwards is turned round
([the rule for bodies](#files-with-several-bodies)). Open prims have null volume.
Subdivision meshes use their polygon cages. Display colors, opacity and
UV coordinates are supported. Shading networks, image assets, clips and
point instancing are outside this geometry importer.

Supply a local file with relative layers below its folder or a self-contained
USDZ. External URLs and references outside the stage root are rejected.
The geometry budget is 256 MiB of layers, 128 layers, 32 composition levels
and up to five million triangles, subject to the workspace limit. To transfer
the result to a renderer, export GLB and reopen it to check dimensions.

## Units

`units=` > the unit the file declares > its record's unit > `settings.unitless_files` (mm) with `W_UNITS_ASSUMED`
(trust-critical, shown at `detail=summary`). `units=` that replaces a declared unit also warns `W_UNITS_ASSUMED`:
pass it for unitless files only. A record that no longer matches its file is not used. SVG without an absolute
size unit (mm, cm, in, pt, pc) is px at 96 dpi, assumed. `units_source` says which applied, `scale_applied` the
factor to mm.

## Kinds

- Triangle formats give `mesh` for a closed manifold, else `surface` with `W_NOT_SOLID`; `watertight` means a valid
  closed solid (next section). B-rep files without a closed solid warn `W_NOT_SOLID`.
- `as_kind` converts: mesh <-> surface, triangles -> pointcloud, brep or asm -> mesh (tessellated: `method` tess;
  asm faces renamed `<part>_<feature>.<role>`), asm -> brep, sketch <-> flat. A mesh never becomes a brep here.
- `io.write` tessellates a brep at `tol_mm`/`angle_deg`, merges an asm for single-mesh formats, and writes a sheet
  part's thickened solid unless `sheet="shell"`.

## Files with several bodies

A mesh file can hold several bodies: closed surfaces, each complete without the others. Every reader of triangles,
`mesh.repair`, scripts and `cad.save` apply one rule, that of the 3MF specification and of slicers:

- A body that lies in no other one is material. If its faces point inwards, it is turned round.
- A body inside another one is a cavity when its faces point inwards. When they point outwards, it lies in material
  that is there already and adds nothing.
- Bodies that overlap are united, and a body that is there twice counts once. Where a cavity of one body lies in the
  material of another one, it is filled.
- A cavity that breaks through the surface of its body by less than 0.01 mm is cut open.
- A body with a material or colour of its own in the material of another one stays, such as the red letters in a white
  plate. Its place is cut out of the body around it, so each volume counts once.

`W_BODIES_FAULTY` names these bodies with volume and place, and says how much the volume differs from the plain sum.
Read it before you trust the part. A cavity that was written with the wrong side out is read as material. So is a hole
that is only drawn as a body with its faces inwards and sticks out of the part: it is no cavity but a body that is
inside out. Cut it out with `mesh.boolean`, or make it a negative part in the slicer.

Separate bodies, real cavities and bodies that only touch stay as they are, without a warning. Bodies touch when they
share corners, edges or faces, when one or several fill a hole or a cavity of another one, and when they overlap by at
most 0.01 mm (0.3 % of its size for a small body), as a press fit does. Where a curved face has coarser facets than that
(a tolerance of 0.05 mm, say), the bodies on both sides may reach deeper into each other. They are united then, and named
like others that overlap (`as_kind=surface` keeps them as they are).

An STL file does not say which triangles belong together. Each of the touching bodies still comes out as a body of its
own, also when they meet in a curved face with other facets on either side (a screw in its nut, two halves that meet in a
relief), and when triangles without area lie on their common edges. Two cases are not certain. When some of the bodies are
inside out, their common faces look the same way, and in rare files two of them are taken for one. And when a body touches
itself in a curved face, as a flat spring does whose coils lie on each other, the warning can name small pieces that nobody
has drawn. Compare `bodies` with what the file should hold, or use a format that keeps the bodies apart, such as 3MF.

What the words mean:

- `watertight` in `io.read`: a valid closed solid. The surface has no gaps, every body faces outwards, and no two
  bodies share material. A model that was read as a solid is one, so `volume_mm3`, `measure.mass` and `check.solid`
  of it agree. The exception is a body that encloses nothing, or one that "could not be judged": it stays as it is, the
  warning names it, and `check.solid` objects to it.
- With `as_kind=surface` the triangles stay as they are in the file, with the same warning. `watertight` is then false
  until the bodies are right.
- `valid` in `check.solid` asks for the same, and for no crossing faces and no slivers. `watertight` there says only
  that the surface is closed. `check.solid` changes nothing; `mesh.repair` puts the bodies of a model right.
- `check.solid model=part.stl` judges the file as it is written, which is what you pass on. The model that `io.read`
  makes of it can be valid while the file is not. `measure.summary` of such a file gives the volume of the material
  and `valid` false.

## Scaled and mirrored copies

A part of an assembly is only turned and moved. A copy that a 3MF plate or a STEP assembly scales, stretches or
mirrors is therefore read as a part of its own. Its name tells the shape: `clip_150pct`, `clip_100x100x300pct`,
`clip_mirrored`, `clip_mirrored_50pct`. The original keeps its name, and equal copies share one mesh.

Parts of an assembly may overlap, as a screw and its thread do. They stay parts, and `io.write` puts a body for each
into the file. Read with `as_kind=mesh` they become one solid by the rule above.

## Helper bodies of a slicer project

A 3MF project of OrcaSlicer, Bambu Studio or PrusaSlicer also holds bodies that are not printed. Modifiers, support
blockers and support enforcers are left out, and so are objects of the 3MF types `other`, `support` and
`solidsupport`. A negative part is cut out of the bodies of its object, as the slicer does. `helpers` lists each one
with its role, its object and what was done; `io.info` shows the same without importing the file. The roles stand in
the slicer's own settings inside the file. When these are missing or do not fit, every body counts as material.

## Names, tags and intents

Stored in the file where the format allows (3MF, glTF, STEP face names) and in a sidecar `<file>.cadforai.json`
(`sidecar=false` skips it and deletes an old one). `restored` is `embedded`, `sidecar` or `none`. An edited file
re-matches faces by fingerprint (`W_REF_UNSTABLE`); faces without a record are `import.f<k>`. Sidecars, buffers,
textures and includes are cache dependencies of a read, also when missing: a sidecar created later is read.

## Accuracy

Mesh formats are exact to the stored numbers: STL, PLY and glTF hold float32 (`W_LOW_RESOLUTION` above 0.001 mm),
OBJ and OFF 10 decimals, 3MF and SVG 12 digits. B-rep files are exact (OCCT); DXF and SVG keep true arcs (100 x 50
plate, 4 x d5 holes: 4921.460 mm2; a flat's holes may sit on another layer). 2D bounding boxes are exact.

## Limits

- `openscad` must be installed (`E_TOOL_MISSING`; `tools.openscad.exe` in `cadforai.json`).
- Splines, ellipses and Bezier paths read as polylines; SVG `image` is skipped (`W_ATTRIBUTES_LOST`).
- For IFC geometry, check the per-element import status before using the assembly volume.
