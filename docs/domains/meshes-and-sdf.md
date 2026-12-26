---
package: WP-mesh
tier: P0
---
# Meshes, SDF sculpting and model transforms

Labelled manifold3d meshes with named faces (`cube.top`, `cut1.cut`): primitives, extrusions, booleans, repair,
decimation, offsets, lattices and SDF sculpts. `model.transform` moves any kind; `model.convert` and `model.align`
take meshes, B-reps and surfaces. Every result states its `method` and accuracy.

## Ops

```
mesh.primitive(shape=box|cylinder|sphere|cone|torus|capsule, size_mm, r_mm, h_mm, r2_mm, minor_r_mm, segments, center)
mesh.extrude(profile, height_mm, twist_deg=0, scale_top=(1,1), divisions=0)
mesh.revolve(profile, angle_deg=360, segments)
mesh.boolean(a, b | [b...], op=union|cut|intersect, expect_bodies) -> volume_mm3 bodies slivers_removed
mesh.boolean_exact(a, b, op=union|cut|intersect) -> volume_mm3 bodies
mesh.hull(models, points_mm), mesh.minkowski(a, b, max_body_pairs=None, max_triangle_pairs=None)
mesh.offset(model, distance_mm, voxel_mm); mesh.hollow(model, wall_mm, voxel_mm, open_faces)
mesh.split(model, plane | cutter) -> volumes_mm3                     models above+below or inside+outside
mesh.pattern(model, linear={n, step_mm, dir} | polar={n, angle_deg, axis, center_mm})
mesh.repair(model, max_hole_mm, voxel_fallback=true) -> holes_filled duplicates_removed watertight volume_delta_pct
mesh.decimate(model, tol_mm | target_tris) -> tris_before tris_after hausdorff_mm
mesh.remesh(model, edge_mm, triangle_limit=None)                      splits edges only
mesh.retopology(model, edge_mm, quads=true) -> tris quads max_dev_mm area_mm2
mesh.smooth(model, iterations=5, keep, method=taubin|normals) -> volume_delta_pct max_move_mm
mesh.bodies(model, action=list|split|keep_largest|drop_small, min_volume_mm3=0.01) -> bodies kept kept_ids
sdf.from_mesh_blend(model, blend_mm, voxel_mm=0.25) -> volume_mm3 bodies voxel_mm
sdf.sculpt(parts, voxel_mm=0.25, mirror_y=false, bounds_mm, meshes)
sdf.lattice(model, kind=gyroid|schwarz_p|diamond, cell_mm=10, wall_mm=1, skin_mm=1, voxel_mm) -> solid_ratio
model.convert(model, to=mesh|brep, tol_mm, angle_deg, method=faceted|primitives) -> volume_delta_pct max_dev_mm
model.transform(model, translate_mm, rotate_deg, axis, angle_deg, about_mm, scale, mirror)
model.align(model, face, to=bed|xy|yz|xz, center=true) -> rotation_deg translation_mm
```

## Cut a small mesh with coincident faces

[mesh.boolean_exact](../ops/mesh.boolean_exact.md) cuts in rational arithmetic: every plane test, every
new corner and the volume are exact. A B-rep is tessellated first. The result is stored in float64
numbers and has to pass `check.solid`.

- Faces may lie flush in any way, also on stepped parts and after both parts were turned. Faces that miss
  each other only by the rounding of their numbers (1e-11 of the largest coordinate) are flush. Blocks that
  touch at x = 3.1 become one body in a union, and their intersection is empty. That covers parts from the 3MF
  files that `io.write` makes (12 digits), also where they meet in a narrow rim, as a box and its lid do.
- An STL file holds 7 digits. Parts that fit each other come out of it with gaps and overlaps of some millionths
  of a millimetre. Films of that kind are taken out when a body is left, and `W_SLIVERS_REMOVED` says how much they
  hold. `volume_mm3` still counts them. Thin skins that hang on a body stay. When only films are left, they are the
  result, with `bodies` 0 and `W_BODIES_FAULTY`: that is what the intersection of two such parts says when they touch
  and do not collide.
- `accuracy.rel` says how far the volume may be off because corners were moved into a common plane. It is 1e-12 for
  plain numbers, and more for thin parts out of files, for tiny overlaps of turned parts and far from the origin.
- A union joins all that touches or overlaps, also bodies of one part. A cutting tool may consist of such bodies.
- A part may touch itself in a point or along a line, such as a block with a round void that just reaches a wall.
- An empty result gives `E_GEOM_EMPTY`. The message states the volume when a film is left that is too thin for a mesh.
- `E_GEOM_OP_FAILED` states the exact volume, and the place where the result would be no valid solid. The usual
  reason is a solid that would touch itself along an edge only.
- `E_MODEL_INVALID` names an operand that is broken itself. `mesh.repair` puts it right when bodies overlap or are
  inside out. It does not help a surface that crosses itself: `mesh.boolean` takes such a part, but counts twice
  what overlaps in it.
- Every volume is checked with the floating-point kernel of `mesh.boolean`, set to its finest precision. When the
  two differ by more than rounding, the answer is an error that says by how much.
- Places that are thin by shape stay, such as the rim between two balls. `check.solid` lists them as slivers.
- Names, tags and materials stay on their faces. `W_ATTRIBUTES_LOST` names what is dropped: texture coordinates,
  vertex colours, and a material that no face has any more after a union.
- Both inputs together may have up to 8,192 triangles. Complex partitions can hit a second work limit.

Start with `mesh.boolean`. On ten ordinary parts (plates with holes, brackets, an open box, a gear, a ring,
two balls) both gave the same volume, the same number of triangles and the same verdict of `check.solid`.
`mesh.boolean` took 0.03 s each. The exact one took 0.05 to 0.13 s, and 1 s for the ring and the balls. It is
worth its time for overlaps and leftovers below 0.001 mm³ and for parts that small, which `mesh.boolean`
drops, and as a second opinion on a volume.

```sh
cadforai mesh.boolean_exact a=fixture:cube b=fixture:mesh_cube_shifted:dx_mm=5 op=cut save_as=half
cadforai measure.summary model=half@v1
```

The two 10 mm cubes overlap by 5 mm along X. The remaining piece has volume 500 mm³.

## Rebuild topology or soften edges

[mesh.retopology](../ops/mesh.retopology.md) targets a typical edge length. It subdivides,
collapses short edges, flips diagonals and projects relaxed vertices onto the input surface.
Sharp edges and label boundaries limit movement. The result checks the body count, face labels
and Euler characteristic. `max_dev_mm` is the maximum of samples in both directions. Inspect
narrow features separately. Up to 150,000 triangles are allowed, subject to project settings.

```sh
cadforai mesh.retopology model=fixture:cube edge_mm=2 quads=true save_as=rebuilt
cadforai check.solid model=rebuilt@v1
```

The saved solid has 300 triangles. Open `files.topology` for an OBJ with 150 quadrilateral
faces in this example. In general each accepted quad replaces two triangles in the OBJ.
The remaining faces are triangles. Use `quads=false` for a triangle-only OBJ. Reapply vertex
attributes after rebuilding.

[sdf.from_mesh_blend](../ops/sdf.from_mesh_blend.md) converts a closed part to a signed
distance field, opens and closes it with a ball, then extracts a mesh. A zero radius still
samples the field. Narrow walls may disappear and small gaps may close. Check body count,
volume and critical dimensions at a second, finer `voxel_mm`. The half-voxel figure describes
the final field extraction. Multiple offsets and the original tessellation add error.

To join the rounded solid to an implicit shape over MCP, call `sdf.from_mesh_blend` with
`{"model":"fixture:cube","blend_mm":1,"voxel_mm":0.25,"save_as":"base"}`. Use the returned
revision in the `meshes` list of [sdf.sculpt](../ops/sdf.sculpt.md). A mesh part selects its
entry by zero-based index. Its `blend_mm` controls the join with the preceding parts.

```json
{
  "meshes": ["base@v1"],
  "parts": [
    {"id":"base","shape":"mesh","index":0},
    {"id":"boss","shape":"sphere","center_mm":[0,0,10],"r_mm":3,"blend_mm":1}
  ],
  "voxel_mm": 0.25
}
```

## Repair and sculpt examples

```
cadforai mesh.repair model=scan.stl --save scan
-> "holes_filled 1, duplicates_removed 0, watertight True; the input (not a closed solid) is closed now (units assumed)"
```

A closed mesh keeps its triangles. Only bodies that are inside out, there twice or overlap are put right, with
`W_BODIES_FAULTY` ([the rule for bodies](io.md#files-with-several-bodies)).

PowerShell (dict and list values need `--json -`; bash: `cadforai sdf.sculpt --json - < sculpt.json`):

```
@'
{"parts": [{"id": "body", "shape": "capsule", "a_mm": [0, 0, 5], "b_mm": [0, 0, 15], "r_mm": 5},
 {"id": "head", "shape": "sphere", "center_mm": [0, 0, 22], "r_mm": 4, "blend_mm": 1}], "voxel_mm": 0.5}
'@ | cadforai sdf.sculpt --json -
-> "volume_mm3 1548.16, bodies 1, tris 2038", models.out sculpt1@v1, accuracy abs_mm 0.25
```

## Names

Faces are `<feature>.<role>[<key>]`; pass `feature=` so two ops never share a name. A name held by several boolean
operands becomes pieces `<name>~1`, `~2` (centroid x, y, z); the bare name selects them all. A tag stays on the piece
it was put on. Cut faces are `<feature>.cut`; pattern copy 0 keeps its names, copy k is `<feature>.side[+x,k]` (source
feature first in the key when the model has several: `pat.top[boss,1]`); offsets keep source names, rounds are
`<feature>.round`; repair fills are `<feature>.fill`; sculpt faces name the part with the smallest |distance|. Hull and
minkowski reset names.

## Accuracy

- Round primitives and revolutions are polygon-exact (`abs_mm`: sagitta around plus along the meridian); booleans,
  splits, patterns and transforms are exact up to floating point; `hausdorff_mm` is measured (20k samples a side).
- Voxel ops (offset, hollow, sculpt, lattice, repair fallback) use exact distances near the level: within
  `voxel_mm/2`; hollow and lattice cut with an exact boolean, so outer faces stay exact.
- `model.convert method=primitives` fits planes only so far: curved regions are E_NOT_IMPLEMENTED (retry faceted).

## sdf.sculpt parts

`{"id", "shape", <keys>, "op": add|cut|keep, "blend_mm"}` in order (smooth union, subtraction, intersection;
`blend_mm` is the fillet where a part meets the field so far). Keys (mm, deg, directions [x, y, z]): sphere
`center_mm r_mm`; ellipsoid `center_mm radii_mm rotate_deg`; capsule `a_mm b_mm r_mm r2_mm`; tube `points_mm
r_mm|radii_mm spacing_mm smooth`; box `center_mm size_mm rotate_deg round_mm`; cone `a_mm b_mm r_mm r2_mm`; torus
`center_mm major_mm minor_mm axis`; revolve `profile_mm center_mm`; plate `origin_mm u v outline_mm thickness_mm`;
spike `base_mm tip_mm width_mm thickness_mm tip_r_mm flat`; halfspace `point_mm normal` (add it only with
`bounds_mm`, the clip box). `mirror_y=true`: each part acts on both sides of y = 0 (give pairs once).

## Control refinement and verify shape

`mesh.remesh` subdivides the existing surface. Equal edge divisions work well for
regular triangles. On long walls, the operation pairs the long sides and connects
matching subdivision points. Remaining edges above the target are bisected on both
incident faces. This preserves the planar source, including face labels and separate
UV or colour values on opposite sides of a seam. A denser mesh from an STL still
follows its original flat faces.

```sh
cadforai mesh.remesh model=fixture:cube edge_mm=2 --save refined
cadforai measure.summary model=refined@v1
```

In a new workspace the cube goes from 12 to 768 triangles. The longest edge is
about 1.768 mm and the volume stays 1,000 mm³. Compare `area_delta_mm2` and
`volume_delta_mm3` with the source. These deltas are signed. Use a deviation check
if local differences matter. The operation leaves short edges and existing
sharp features in place. It does not smooth the object or guarantee equal angles.

Subdivision checks body count, the Euler characteristic (vertices minus edges plus
triangles), names, channels, bounds, area and volume before returning a model.
`bbox_error_mm` measures the largest change of a bounding coordinate. A failed
invariant returns `E_GEOM_OP_FAILED`. These checks apply to the tessellated input.

The triangle budget is checked before each subdivision. If the requested length
would exceed it, `E_TOO_LARGE` suggests a conservative value for uniform subdivision.
When the input already exceeds the budget, increasing the target length cannot
remove triangles. Consider `mesh.decimate` on a separate revision and check deviation.

To limit just one operation, set `triangle_limit`. The effective value is the
smaller of that limit and `settings.max_tris`. For example, a 10 mm cube
remeshed at a 4 mm edge target with a limit of 200 returns 192 triangles.
Check `growth_ratio`, the maximum edge and the signed changes in area and
volume. A larger `edge_mm` changes the requested resolution. Review that
trade-off before applying a suggested retry.

## Combine disconnected or concave solids

The Minkowski sum uses both models' actual coordinates. Translating one operand
translates the result. Centre the second shape at the intended reference point.
The six extreme coordinates of a sum must equal the corresponding sums of input
extrema. See `bbox_error_mm` for the largest discrepancy. For a cost guard on
complex single bodies, set `max_triangle_pairs`. Two 12-triangle cubes require
a budget of at least 144. This product measures input complexity. Actual memory
also depends on concavity, overlap and the intermediate solids.
To test two separate 10 mm cubes with a 3 mm gap, send this to `cad_call`.

```json
{
  "op": "mesh.minkowski",
  "params": {"a": "fixture:two_boxes:gap_mm=3", "b": "fixture:cube:size_mm=1"}
}
```

Both resulting bodies are 11 mm cubes, with 2,662 mm³ combined volume and a 2 mm
gap. For smaller initial gaps the grown shapes can overlap, and only the union
contributes to the reported volume. Inspect `bodies`, `size_mm`, `area_mm2` and
`tris` before using the result. Select new faces after `W_NAMES_RESET`. The
operation can report progress and check cancellation between component pairs.
Wait for any returned job ID with `cad_job` before dereferencing `models.out`.

Use `max_body_pairs` to bound the number of input body combinations. Six
separate bodies in each input give 36 pairs. A limit of 35 returns
`E_TOO_LARGE` before starting the sums. Inspect `mesh.bodies` on both
inputs before choosing a subset. The output body count can be smaller
after union. Read `body_pairs`, `bbox_min_mm` and `bbox_max_mm` to verify
the requested workload and final placement. The pair limit cannot bound
the cost of an individual concave pair.

## Prepare a textured model for display

Use the `asset` operations to make presentation copies of a part. Keep
the original mechanical revision for subsequent design work. B-reps are
tessellated. Each painted or unwrapped model has kind `surface` and is saved
beside the part, as `<model>-materials` or `<model>-uv_unwrap` without `save_as`.

The following calls work through `cad_call` in a fresh workspace. Use the
actual returned model and file references when repeating them.

| Operation | Parameters |
|---|---|
| [asset.materials](../ops/asset.materials.md) | `{"model":"fixture:cube","assign":{"cube.top":"paint_red","cube.bottom":"blue"},"save_as":"painted"}` |
| [asset.uv_unwrap](../ops/asset.uv_unwrap.md) | `{"model":"fixture:cube","max_stretch_ratio":0.1,"save_as":"mapped"}` |
| [asset.texture_bake](../ops/asset.texture_bake.md) | `{"model":"mapped@v1","source":"painted@v1","size_px":256}` |

Use the returned `files.texture` in the next call. Replace the example path
in the palette with the actual PNG path.

```json
{
  "model": "mapped@v1",
  "assign": {"all":"finish"},
  "palette": {"finish":{"texture":"out/baked.png","roughness":0.25}},
  "save_as": "textured"
}
```

Call `asset.materials` with that object and then
`io.write(model="textured@v1", path="out/finished.glb", sidecar=false)`.
Read the GLB with `io.read` and `as_kind="surface"` to check geometry and
rebake with that revision as the source. A self-contained GLB can carry
the image inside the file. The local CAD viewer displays face base colors.
Inspect the baked PNG or a texture-aware GLB preview for the complete map.

### Materials and coordinates

- Select disjoint label groups by face or tag, or use `all`. Inspect
  `assigned` and `tris_assigned`. A named CSS color or its `paint_`
  variant supplies the color. Other new names start neutral. Use
  `palette={"coat":{"base_color":"#2266ab","metallic":0.3,"roughness":0.4}}`
  with `assign={"cube.top":"coat"}` for explicit factors. RGB and RGBA
  component lists use values from 0 to 1. Textures require existing UVs.
- The unwrap groups adjacent triangles into charts, splits sharp seams and
  divides charts that exceed the area-stretch limit. A cube has six planar
  islands. The metric compares each triangle's area to its share of the
  island's original area. Check `coverage_ratio` and `padding_ratio`.
  Save a source copy before replacing existing texture coordinates.
- Baking interpolates source colors or samples the source texture using the
  nearest surface point in the same model frame. Check `transfer_mm` when
  source and target differ. It is null for a constant-color shortcut.
  The PNG is square, 4 to 4,096 pixels on a side. Uncovered pixels are
  transparent. Overlapping UV interiors use the first triangle. Review
  `overlapping_texels`, `ignored_tris` and warnings before delivery.

### Compare levels of detail

Run [asset.lod](../ops/asset.lod.md) with
`{"model":"fixture:icosphere:k=5,r_mm=10","ratios":[1,0.5,0.25]}`.
Check each row of `levels` and select the corresponding `models.lod0`,
`models.lod1` or `models.lod2`. The table gives the requested and actual
ratios, triangle count and sampled symmetric Hausdorff deviation in mm.
Each reduced level uses the original input as its reference. The sampled
maximum can miss a localized error. Inspect `accuracy.abs_mm` and verify
critical geometry against the original. Some requested counts cannot be
reached while retaining open boundaries and material borders.

## Limits

- More than `settings.max_tris` triangles (remesh, segments, divisions, pattern n) or 120 M voxels (sculpt 150 M) is
  E_TOO_LARGE with a retry value; `mesh.bodies` splits at most 20 bodies.
- `mesh.minkowski` of non-convex meshes takes minutes (a heavy job); `mesh.offset` grows and rounds faster.
- Taubin smoothing collapses coarse CAD meshes (check `mesh.volume_change_pct` warns above 2 %): remesh first.
- Hollow cavities without `open_faces` are enclosed (resin and powder parts need drain holes).
