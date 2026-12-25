---
package: WP-part
tier: P0
kernels: brep
---
# Exact B-rep parts and sheet metal

`part.*` builds and edits exact solids (OCCT through build123d) with stable face names; `sheet.*` makes sheet-metal
parts, unfolds them to DXF-ready flats and recognises them in plain solids. Every op needs the `brep` dependency
(signatures: `cadforai ops part`, `cadforai ops sheet`).

## Names

Faces are named `<feature>.<role>[<key>]`; `feature=` sets the feature id (default `<op short><n>`). Names come from
the kernel's history, so they survive parameter changes; a face split in two becomes `name~1`, `name~2` (by centre
x, y, z), and a selector that now matches several faces raises `E_REF_AMBIGUOUS`. When a later step changes the number
of pieces, a number can go to another one, so put a [tag](../ops/model.tag.md) on a face you need again: it stays
there, and `W_TAG_LOST` says when the face is gone.

| op | roles |
|---|---|
| primitive | box `top bottom side[+x|-x|+y|-y]`; cylinder, cone `top bottom wall`; sphere, torus `surface` |
| extrude, sweep | `start end side[<sketch edge key>]` (a `sketch.rect` gives `side[n|e|s|w]`, corners `side[ne]`...) |
| revolve, loft | `face[<edge key>] start end`; loft `side[k]` (edge index of the first profile, holes after) |
| fillet, chamfer | `blend[<edge name>]` (corner patches `blend[<vertex>]`), `bevel[<edge name>]` |
| shell, offset | `inner[<face>]` for each inner wall (open or closed shells); offset joins `blend[<edge or vertex>]` |
| hole | `wall[i] floor[i] tip[i] cbore_wall[i] cbore_floor[i] csk[i]`, i = index in `at_mm` |
| pattern, mirror | copy index appended: `pat.wall[2]`, `pat.side[+x,2]`; images `mir.mirror[<name>]` |
| split, cutters | `cut` |
| sheet | `face`, free edges `edge[<key>]`; flange `bend[<edge>] flange[<edge>]`, edges `edge[tip|end_a|end_b]`; `hem[<edge>]` |

## Direct edits and surface patches

Use [part.move_face](../ops/part.move_face.md) to change a solid without rebuilding its original
sketch. Identify a plane with `model.faces` and pin the input revision. A positive offset grows
the solid along the outward normal. A negative one removes material. Adjacent walls retain
their slope and through holes extend with the moved face. The edit can fail at a disappearing
wall. Try a smaller offset and measure the result before continuing.

```sh
cadforai part.move_face model=fixture:part_plate face=plate.end distance_mm=2 save_as=plate
cadforai part.variable_fillet model=plate@v1 'edge=plate.side[e]^plate.side[n]' 'radii_mm=[1,2,1]' save_as=plate
cadforai measure.summary model=plate@v2
```

The first operation grows a 60 × 40 × 8 mm plate to 10 mm thick and returns 24,000 mm³.
[part.variable_fillet](../ops/part.variable_fillet.md) follows the entire tangent chain of
the selected edge. Two values give a linear ramp in kernel order. Extra values set evenly
spaced stations. Equal values reproduce a constant fillet. Use matching end radii on a
closed loop and inspect the resulting blend for tight corners.

To turn a closed sketch into a thin solid, pass each `models.out` reference to the next call.

```sh
cadforai part.surface_fill 'boundary=fixture:part_rect:w_mm=24,h_mm=9,z_mm=5::all' save_as=patch
cadforai part.thicken model=patch@v1 thickness_mm=4 both=true save_as=wall
cadforai check.solid model=wall@v1
```

[part.surface_fill](../ops/part.surface_fill.md) returns 216 mm², no solid bodies and four
open edges in this example. For a hole in a shell, supply `model` and select one loop of its
free edges. The operation sews the patch and closes the body when the last opening is filled.
Planar loops stay planar. Curved patches match boundary positions and may meet neighbouring
surfaces at an angle. Check `open_edges` and `bodies` before using the result as a solid.

[part.thicken](../ops/part.thicken.md) offsets one face or a connected open shell. The
example spans Z = 3 to 7 mm and encloses 864 mm³. With `both=false` the full offset follows
the face normals. Keep the requested thickness below local curvature and gap limits.

## Profiles, holes and threads

Sketch loops that cross fill even-odd, as sketch areas and `mesh.extrude` do. `part.revolve` needs its axis in the
sketch plane (an XY sketch turns about x or y; sketch on xz or yz to turn about z). `at_mm` is in the face frame: on
faces parallel to XY the global X and Y; otherwise origin at the face centroid, y = +z projected on the face (up the
slope), x = y x n (seen from outside); [x, y, z] points project along the normal. `spec="M6"` reads `std.hole_spec` (ISO 273 clearance by `fit`, tap drill for `tapped`, cbore/csk sizes); explicit
sizes win. Blind tapped holes end in a 118 deg point (`tip[i]`), others are flat (`floor[i]`). `part.thread` is
cosmetic by default with a `thread_<k>` tag, a `dimension` intent and `meta.threads` for exporters. `modelled=true`
cuts the ISO 68-1 groove along a helix, may stop up to 0.2 P short of a face end, and checks its own volume.

### Verify the threaded end

Use the named cylindrical wall returned by the hole or boss operation. A blind tap
can have a hollow conical point beyond the end of the cylinder. The operation tests
material at the rim to identify the open end. If both ends are open the higher
coordinate along the cylinder axis is the starting end.

Read `start_mm`, `direction` and `end_mm` in the input model coordinates. Compare
`requested_length_mm` with `length_mm` and `end_relief_mm`. A 6 mm nominal thread
in a blind 8 mm deep bore with 1 mm pitch can finish slightly short of the end.
The reported axis points span the actual threaded length. A cosmetic annotation
has zero `volume_removed_mm3`. A modeled cut requires a complete cylindrical wall
with an open end and verifies the removed material against the swept profile.
If the kernel cannot make a clean cut, review its error before considering a
cosmetic annotation. Exporting an annotation alone does not produce a physical groove.

Use the same `hand` as the mating screw. The default is `right`. For `left`,
`lead_mm` is negative relative to a positive rotation about the reported
`direction`. The start and end still follow the selected wall. Compare the
requested `min_full_turns` to `full_turns` after trimming. A 2.5 mm span at
1 mm pitch contains two whole pitches, so a three-turn check fails even though
the operation succeeds. `unused_wall_mm` includes the intentionally unthreaded
part of the cylinder and any end relief. These numbers describe a design.
Measure runout, gauge fit and effective load-bearing engagement separately.

### Remove a hole without opening its floor

Use the model revision containing the indexed feature. For example, on a plate
with two blind holes named `mount.wall[0]` and `mount.wall[1]`, inspect the first
wall and floor or tip together. The default `hole_policy="require_all"` rejects
an incomplete selection of a recognized hole and lists related references in
`error.candidates`. If the goal is to fill the whole first hole, pass the following
to `cad_call` after confirming the revision and the additional faces.

```json
{
  "op": "part.defeature",
  "params": {
    "model": "plate@v2",
    "faces": "mount.wall[0]",
    "hole_policy": "complete",
    "save_as": "filled"
  }
}
```

Completion follows adjacent indexed wall, floor, tip, counterbore and countersink
faces from the same feature. On a STEP import without those names, the operation
can also recognise simple complete circular boundaries on a common axis.
Set `audit_material=true` to measure the common solid and report `added_mm3`,
`removed_mm3` and their sum `changed_mm3`. The signed `volume_change_mm3`
alone can hide changes that cancel. Compare `bodies_before` and `bodies_after`.
Use `max_change_mm3` to enable this audit and reject edits exceeding a volume
budget before publishing a revision. Filling a 10 mm diameter through hole in
an 8 mm plate adds about 628.319 mm³. A 628 mm³ budget rejects that edit.
For tiny features, compare the change with the volume integration accuracy.

`hole_policy="selected"` explicitly allows editing just the given faces. Removing
only the bottom face can extend a blind opening all the way through the part.
Read `removed_refs`, `added_refs` and `inferred_refs` against the input version.
`inferred_refs` lists the faces identified from geometry. The `neighbours` table
reports which adjacent names still exist. Use `model.faces` to verify their geometry
on the output. Filling a hole should increase volume. Reopen any exported STEP file
and check the body count, volume and the features that should remain.

### Work with imported holes

1. Use `io.read` with `as_kind="brep"` for a single STEP component when its placement
   should be applied to editable geometry. A file can represent a rotated part as one
   assembly occurrence. Preserve a separate assembly import when placements or multiple
   instances matter.
2. Read `measure.features` with `kinds=["holes"]` and inspect the diameter, depth and
   wall reference. Use the actual reference from that revision. A possible thread size
   in the table cannot establish the design intent.
3. Before removing a blind cavity, keep the default `hole_policy="require_all"`.
   Review any omitted faces in the conflict response. After confirming the intended
   group, pass `hole_policy="complete"` with the selected wall and a separate output
   name. Check all `inferred_refs`, the volume change and the holes still present.
4. On an ambiguous or interrupted boundary, inspect the faces explicitly. Automatic
   completion only accepts full coaxial circular boundaries, planar disks or concentric
   shoulders, and one or two openings into exterior planes. Neighbouring holes that
   share an exterior face are separate. A failed operation leaves the input intact.

The [round-trip tests](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_imported_features.py) build independent
STEP solids without project metadata. They check separate adjacent holes, rotated blind
threads, countersinks, counterbores and an intersecting-bore rejection.

## Sheet metal

A sheet part is a reference shell plus `meta.sheet` (thickness, inside radius, K-factor, surface); measure and
check ops see the shell thickened. Profiles (`sheet=sheet:<id>`, listed by `cadforai profile
ls sheet`) give defaults; explicit values win; no thickness is `E_PARAM_MISSING`; a K-factor or radius left at its
default (0.5, t) warns `W_ESTIMATE`, again in `sheet.unfold`. `sheet.flange` length is the outside length from the
outer virtual sharp (shorter than the setback (r + t) tan(angle/2): `E_PARAM_RANGE` with a retry); `position` puts
the bend's near tangent back from the edge by 0 (`bend_outside`), r tan(angle/2) (`material_inside`),
(r + t) tan(angle/2) (`material_outside`) or BA/2 (`center`). Unfold develops each bend at r + K t:

- allowance BA = angle x (r + K t), deduction BD = 2 (r + t) tan(angle/2) - BA (null for hems and curls, 180 deg
  and more: no outside setback);
- an L with outside legs 20/30, t2 r2 K0.5 unfolds to 46.7124 mm (BA 4.71239, BD 3.28761);
- the flat has layers `CUT`, `BEND_UP`, `BEND_DOWN` (lower-left corner at the origin); `flat_size_mm` is its
  [x, y] extent as laid out.

`sheet.flange`, `hem` and `unfold` refuse plain solids with `E_KERNEL_MISMATCH` and `retry {"op":
"sheet.from_solid", "with": {"model": ...}}`; `sheet.from_solid` (inside or outside surface) requires the surface to
thicken back into the solid, so varying thickness is `E_GEOM_OP_FAILED`. `part.*` ops refuse sheet models.

### Offset a strip and trim a rim

[sheet.jog](../ops/sheet.jog.md) spends material from the existing flat blank
on two opposing bends and a straight web. Choose a straight outside edge of a
single planar sheet face. That side moves. Positive offsets step towards the
face normal. The absolute offset includes the thickness. The reference surfaces
of a 1 mm sheet with a 10 mm outside step are 9 mm apart. The optional
`position_ratio` divides the remaining straight length between the fixed and
moving sides. The default 0.5 centers the step.

```json
{
  "model": "fixture:part_sheet_flat:w_mm=80,h_mm=32,t_mm=1",
  "edge": "base.edge[e]", "offset_mm": -8, "angle_deg": 60,
  "position_ratio": 0.5, "save_as": "offset"
}
```

Run `sheet.unfold` on the returned `models.out`. Check the 2,560 mm² area,
one bend in each direction and the selected K-factor. The web needs positive
length after the two bends. A fold crossing a hole can require another location.

[sheet.miter](../ops/sheet.miter.md) trims positive angles and extends
negative angles on one planar flange. Select vertices directly or use a
rim edge such as `fl.edge[tip]` and `end="first"`, `"last"` or `"both"`.
Endpoints are sorted by X, then Y and Z. On
`fixture:part_sheet_l:a_mm=30,b_mm=24,w_mm=30`, a 45° cut on the first
corner of that edge removes a 20 × 20 mm right triangle. The remaining
flange is 400 mm². The bend stays square.

### Form a panel

[sheet.form_tool](../ops/sheet.form_tool.md) takes a planar sheet face,
`at_mm` in the same frame as `part.hole`, a tool and its dimensions.
For example, use `face="base.face"`, `tool="emboss"`, `at_mm=[[0,0]]`,
`depth_mm=1` on `fixture:part_sheet_flat:w_mm=40,h_mm=40,t_mm=1`.
The default 10 × 10 mm tapered emboss leaves 1,600 mm³ of metal.

- A dimple uses a spherical cap. An emboss uses a tapered rectangular cap.
  Both translate the underside by the original thickness along the panel normal.
- A louver cuts two side slots and bends a tongue along the local X direction.
  Its nominal depth is the rise of the tongue's middle surface. Check
  `relief_mm3` against the difference between blank and finished volume.

Use the returned solid for interference checks and STEP export. Keep the
source sheet for developing the blank. The formed solid carries `W_ESTIMATE`
because tooling clearances, material flow, local thinning and springback need
separate validation.

### Flatten a surface for a template

Use [flatten.surface](../ops/flatten.surface.md) on selected faces.
The wall of `fixture:cylinder:r_mm=10,h_mm=20,kernel=brep` selected with
`faces="cylinder.wall"` gives a rectangle 20π mm by 20 mm. A simple
conical wall gives an annular sector. Planar faces with lines, arcs and
circles retain the original curves. The output layer is `OUTLINE`.

Other connected open patches use a [least-squares conformal map](https://www.cs.jhu.edu/~misha/Fall09/Levy02.pdf)
and a uniform scale chosen to minimize squared relative edge strains.
The optional `files.mapping` archive contains source positions, indexed triangles
and their planar coordinates in millimetres. A meshed cylinder is opened
between its two rims along a shortest edge path. The result follows the
polygon chords. `max_strain_pct` is the maximum absolute relative edge-length
change in percent, with `W_ESTIMATE` for significant distortion. Split a
closed, disconnected, inverted or overlapping region into simpler patches.
Use `sheet.unfold` for the neutral fibre of bent stock.

Write the pattern with `io.write` to a DXF. Reopen with
`io.read(path="out/wrap.dxf", as_kind="flat")` to retain named layers.
Compare the area and contours before cutting. For a jog also verify
`CUT`, `BEND_UP` and `BEND_DOWN`.

## Failures and warnings

Results must pass `BRepCheck_Analyzer` (`E_GEOM_OP_FAILED`) and enclose volume (`E_GEOM_EMPTY`). A fillet too
large gives `retry.radius_mm` = 0.95 x the largest radius that works (also `max_radius_mm`); chamfers give
`retry.distance_mm`. Unused size parameters are `E_PARAM_CONFLICT`. Warnings: `W_PART_NO_EFFECT` (a union or cut
changed nothing), `W_PART_HOLE_BREAKOUT`, `W_PART_EDGES_SKIPPED` (seams), `W_PART_PROFILE_OFF_PATH`,
`W_PART_COINCIDENT`. `part.heal` is valid only when `BrepModel.check()` (self-intersections too) finds no failure.

## Accuracy and limits

- Volumes and areas: BRepGProp on exact geometry, rel 1e-6; unfold lengths abs 1e-6 mm.
- `part.extrude until` takes planar faces only (curved: `E_NOT_IMPLEMENTED`; extrude and trim instead).
- A flat hem folds about 0.001 mm because the two legs cannot touch.
- Stored free-edge names such as `fl.edge[tip]` are accepted by the sheet commands.
