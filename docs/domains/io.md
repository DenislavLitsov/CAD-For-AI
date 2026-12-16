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
       watertight names restored healed; models.out
io.write(model, path, format=None, units=mm|cm|m|in, tol_mm=0.01, angle_deg=2, binary=true, layers=None,
         sidecar=true, sheet=solid|shell)
    -> path format bytes tris faces entities units sidecar; files.out (+ files.sidecar)
io.info(path | content, format=None, encoding=text|base64)
    -> format bytes units_declared objects tris faces entities points version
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
| STEP, IGES, BREP `[brep]` | brep; STEP assemblies -> asm | STEP AP214 with face names; IGES solids | header |
| DXF | sketch (one layer) or flat | R2000 lines, arcs, circles, polylines, text | `$INSUNITS` 1-24 |
| SVG | sketch or flat | `viewBox` = bounding box | width + viewBox |
| SCAD | mesh via OpenSCAD (`tool:openscad`) | - | mm |

STL and 3MF never import trimesh; 3MF needs no lxml. Plugins add formats with `@reader` / `@writer`.

## Units

`units=` > the unit the file declares > its record's unit > `settings.unitless_files` (mm) with `W_UNITS_ASSUMED`
(trust-critical, shown at `detail=summary`). `units=` that replaces a declared unit also warns `W_UNITS_ASSUMED`:
pass it for unitless files only. A record that no longer matches its file is not used. SVG without an absolute
size unit (mm, cm, in, pt, pc) is px at 96 dpi, assumed. `units_source` says which applied, `scale_applied` the
factor to mm.

## Kinds

- Triangle formats give `mesh` for a closed manifold, else `surface` with `W_NOT_SOLID`; `watertight` means a valid
  closed solid. B-rep files without a closed solid warn `W_NOT_SOLID`.
- `as_kind` converts: mesh <-> surface, triangles -> pointcloud, brep or asm -> mesh (tessellated: `method` tess;
  asm faces renamed `<part>_<feature>.<role>`), asm -> brep, sketch <-> flat. A mesh never becomes a brep here.
- `io.write` tessellates a brep at `tol_mm`/`angle_deg`, merges an asm for single-mesh formats, and writes a sheet
  part's thickened solid unless `sheet="shell"`.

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
- Byte-identical files at two paths share one cache entry (core issue fix-io/C1): use `--no-cache` to compare them.
- `io.ifc` and `io.usd` are reserved contracts (`E_NOT_IMPLEMENTED`; a plugin can implement them).
