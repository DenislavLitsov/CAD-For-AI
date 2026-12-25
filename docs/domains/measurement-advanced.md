---
package: WP-measure-b
tier: P0
---
# Advanced measurement and model comparison

Wall thickness, clearance, curvature, draft, deviation from a model or scan, symmetry, features, capacity,
silhouettes and the difference between two versions, each with its method and accuracy.

## Ops

```
measure.thickness(model, of=material|gap, method=ray|sphere|layer, limit_mm=0.8, region=None, voxel_mm=None,
    samples=20000, top_k=5, sample_file=false) -> min_mm p05_mm median_mm max_mm thin_area_mm2 spots{n, top[at thickness_mm area_mm2 ref]}
measure.clearance(a, b, search_mm=5, pose={}) -> min_gap_mm interference_mm3 point_a_mm point_b_mm ref_a ref_b
measure.curvature(target, at_mm=None, top_k=5) -> k1_per_mm k2_per_mm mean_per_mm gauss_per_mm2
    min_convex_radius_mm min_concave_radius_mm spots
measure.draft(model, pull="+z", min_draft_deg=1) -> min_draft_deg area_below_mm2 negative_area_mm2
    buckets(range_deg area_mm2) faces(ref min_deg max_deg area_mm2)
measure.deviation(a, b, align=none|pca|icp, samples=20000, signed=true) -> hausdorff_mm a_to_b_max_mm
    b_to_a_max_mm mean_mm rms_mm p95_mm overlap_ratio worst transform; files.signed_map (npz)
measure.symmetry(model, max_planes=7, tol_mm=0.01) -> planes(normal offset_mm score_mm) axes(axis point_mm order)
measure.features(model, kinds=all) -> holes(ref d_mm depth_mm through cbore csk thread_match) fillets(ref r_mm
    convex) chamfers(ref angle_deg width_mm) pockets(refs depth_mm min_width_mm) bosses(ref d_mm h_mm)
    ribs(ref thickness_mm height_mm length_mm) slots(ref width_mm length_mm) counts
measure.capacity(model, up="+z", voxel_mm=None) -> capacity_ml cavity_mm3 fill_height_mm spill_at_mm
measure.silhouette(model, view=top|bottom|front|back|left|right, simplify_mm=0.05) -> width_mm height_mm area_mm2
    loops; models.out (sketch)
model.diff(a, b) -> d_volume_mm3 d_area_mm2 d_bbox_mm faces_added faces_removed faces_moved(ref d_mm)
    faces_changed(ref d_area_mm2) unchanged
measure.gdt(model, frame) -> value_mm ok margin_mm point_a_mm point_b_mm
```

```
cadforai measure.thickness model=fixture:tube:kernel=brep limit_mm=2.5        # min 2.000 (chord 0.01)
cadforai measure.deviation a=part b=scan align=icp                         # scan = a point cloud
cadforai measure.features model=bracket kinds=holes,fillets
cadforai measure.clearance a="rig::arm/all" b="rig::target/all" pose='{"hinge": "90deg"}'   # bash
@'
{"a": "rig::arm/all", "b": "rig::target/all", "pose": {"hinge": "90deg"}}
'@ | cadforai measure.clearance --json -                                   # PowerShell
```

## Inspect wall samples

Request `sample_file=true` to save a CSV in `files.samples`. The usual response stays compact.
Each row contains `x_mm,y_mm,z_mm,thickness_mm,area_mm2,label` in the input model's coordinate
frame. The label is local to this mesh. Use named references from the result's spots for follow-ups.
These are the finite measurements used for the minimum and area-weighted percentiles. A ray with
no opposing hit does not add a zero. The sum of `area_mm2` for rows strictly below `limit_mm`
reproduces `thin_area_mm2`. Treat the reported minimum as a sampled estimate.

Pass the following to MCP `cad_call` for a repeatable example.

```json
{"op":"measure.thickness","params":{"model":"fixture:tube","limit_mm":2.5,"method":"ray","samples":2000,"sample_file":true}}
```

The minimum is about 1.9981 mm on the 72-sided tube. Read a few rows or compute aggregate
statistics locally instead of putting the entire file into an agent conversation. The viewer's
[Print maps](../viewer.md#inspect-print-maps) use the same inward-ray measurements.

## Algorithms

- Thickness: `ray` along the inward normal from area-weighted samples; `sphere` the largest inscribed ball; `layer`
  the largest disk in exact sections every `voxel_mm`. A ball stopped by an adjacent face (an edge, or a curve's
  next facet) takes the ray value. `of=gap`: the empty space in the bounding box.
- Clearance: two B-reps exactly (`BRepExtrema`, common volume), else meshes (closest pairs, crossings,
  intersection). Solids are volumes: a part, face or point inside another is 0 away.
- Curvature: closed forms on B-rep planes, cylinders, cones, spheres, tori; other faces `BRepLProp_SLProps`
  samples; mesh primitive fits exact, others discrete (`W_ESTIMATE`). Positive is convex, k1 >= k2.
- Draft: asin(n . pull); face ranges include critical points and edges (a curved face crossing the horizontal
  reads 0); areas are integrated on triangles.
- Deviation: exact distances; maxima also at vertices and edges; + where b lies outside a; a cloud is read at its
  points; `icp` refines `pca`; sketches and flats compare 2D outlines (`overlap_ratio`).
- Symmetry: planes along principal axes (or hull normals) through the centroid; order n when turns by k 2 pi / n
  pass (n <= 360; 0 = any angle).
- Features: a face graph with edge convexity. Holes with counterbores, countersinks, rounded rims and
  `thread_match` (ISO 261 coarse M1.6-M36 tap drill); fillets; chamfers are narrow planar bevels, `width_mm` the
  setback (`part.chamfer`'s `distance_mm`); pockets have concave or filleted walls and open outward.
- Capacity: a conservative voxel scan finds basins; spill heights are bisected on the exact solid (sub-voxel
  leaks count); exact volume; several basins fill to the first spill level.
- Silhouette: `Manifold.project` along the view; saved as `<model>-silhouette`.
- Diff: faces pair by name, then fingerprint; moved = the surface moved, changed = other trim or size.

## Accuracy and limits

- `method`: `exact_brep`, `exact_mesh`, `tess` (`abs_mm` = chord), `sampled`, `voxel`, `estimate`. Mesh fixtures
  are polygons: the 72-gon tube wall reads 2 cos(pi / 72) = 1.998096.
- Per-metric accuracy for sampled values: deviation maxima, curvature medians (`abs_per_mm`), draft areas
  (`rel`). Minima are over the samples: raise `samples` for small features.
- Clearance beyond `search_mm` reads `search_mm` (`W_ESTIMATE`). Capacity 0 by `voxel`: no basin over ~2 voxels.
- Feature recognition can miss split holes, variable blends and chamfers on round edges.
  Verify the faces of bosses, ribs and slots, especially on triangulated inputs.

## Align a scan and inspect the residuals

[scan.register](../ops/scan.register.md) returns a transformed point cloud
and a 4 × 4 rigid transform in model coordinates. Translation is in the
last column, in mm. The operation preserves the input and rotates any normals.

```json
{
  "cloud":"fixture:box_cloud:dx_mm=1,dy_mm=2,dz_mm=3,rz_deg=5",
  "model":"fixture:box:x_mm=20,y_mm=10,z_mm=5",
  "init":"pca","save_as":"aligned"
}
```

Principal-axis initialization tests proper rotations against the reference
surface. Symmetric shapes can have equally good poses. The box example has
four choices and picks the smallest rotation. Confirm the choice against a
distinguishing feature. Use `init="none"` for a prealigned scan.

The closest-point iterations fit up to 10,000 points. Set `trim_ratio` to
exclude the farthest fraction from fitting when you have documented outliers.
Inspect `fit_points`, `initial_choices`, `history`, `converged` and
`inlier_rms_mm`. The untrimmed RMS, 95th percentile and maximum still use
every scan point. The residuals file is a NumPy archive with `points_mm`,
`distance_mm` and `transform`. Distances refer to the triangle surface,
including tessellation uncertainty for STEP or other B-reps.

The search always ends somewhere, also when the scan does not fit. Pass
`max_rms_mm`, the largest `rms_mm` you accept for this scanner and part, to get
a verdict. Without it there is none. `accuracy.abs_mm` says how far aligned
points may still be from their place on the part. It is twice the sum of the
largest distance that remains and the way the search had left when it stopped
at `tol_mm`. This is a cautious bound: a complete scan with even noise usually
lies much better. Stray points raise it, so discard them with `trim_ratio`. A
sparse scan from one side can be off a little more, because a shift along flat
faces shows only at the points beside their edges.

`W_SCAN_MISMATCH` warns about a scan that does not fit in this place. Its
message says which of these it is:

- The scan is far smaller than the model, so the unit is wrong or it shows only
  a patch. A scan in inches read as millimetres shrinks onto one face and leaves
  only tenths of a millimetre, so read `size_ratio` too. It is about 1 for a
  complete scan.
- All points stay far off for the size of the part: another part or a wrong unit.
- The scan fits better turned or mirrored. A thin or nearly symmetric part lies
  on itself the other way round, and only the points at one hole or notch are
  off. Tried are the turns that keep the box of the part in place, and for a round
  or square part those by the pitch of up to twelve holes. The message gives the
  turn for `model.transform`. Apply it to the aligned scan and register that with
  `init="none"`. `accuracy.abs_mm` then covers the way to that place. With only a
  handful of points at the hole the message gives just their place, and a scan
  without a single one cannot show its side.
- A few points are far off while the others fit. The message gives the place of
  the farthest one. It can be another version of the part, or stray points,
  which `trim_ratio` leaves out.

With this warning, with several equally good poses or without convergence the
verdict is at best `warn`.

Verify with `measure.deviation(a=reference, b=aligned, align="none")` and
pass the result ID to [view.heatmap](agent-interfaces.md#read-a-wall-or-deviation-map).
Low distance alone cannot establish scale, datum correspondence or coverage,
also when `max_rms_mm` is met.
Confirm units and the region observed by the scanner.

## Inspect a geometric tolerance

[measure.gdt](../ops/measure.gdt.md) uses the face names from `model.faces`.
Give it a saved solid or `fixture:bracket` as `model` and one of these
objects as `frame`.

| Control | Frame |
|---|---|
| Flatness | `{"type":"flatness","target":"plate.end","tol_mm":0.05}` |
| Parallelism | `{"type":"parallelism","target":"plate.end","datum":"plate.start","tol_mm":0.05}` |
| Position | `{"type":"position","target":"hole.wall[0]","nominal_mm":[15,0,0],"axis":[0,0,1],"tol_mm":0.1}` |

The aliases `kind`, `ref`, `value_mm` and `datums` match the
[drawing controls](sketch-and-drawings.md#issue-a-dimensioned-pdf).
For position, supply the nominal point during inspection. The axis defaults
to +Z. One planar datum can supply its normal instead. The coordinates stay
in the model frame. Only one datum is supported.

Flatness spans the vertex distances along a least-squares normal and can
overestimate the minimum-zone width. Parallelism uses the reference face
normal. Position is twice the greatest distance from a measured cylinder
axis endpoint to the specified infinite line. A radial error of 0.1 mm
therefore occupies a 0.2 mm diameter zone. See the [form](https://www.keyence.com/ss/products/measure-sys/gd-and-t/type/form-tolerance.jsp)
and [location tolerance](https://www.keyence.com/ss/products/measure-sys/gd-and-t/type/location-tolerance.jsp)
illustrations.

Read `data.ok` separately from the top-level `ok`. Check the signed
`margin_mm`, method, accuracy, reported direction and extreme points.
Mesh inputs use their vertices and fitted primitives. B-rep surfaces use
tessellated samples. The tolerance comparison describes the supplied model
only. This inspection excludes datum simulation, material modifiers and
physical measurement uncertainty.
