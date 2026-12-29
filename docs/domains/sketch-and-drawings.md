---
package: WP-sketch
tier: P0
---
# Sketches and 2D drawings

Constrained sketches (dof, free entities, conflicts), shapes, SVG paths, traced images and sections become `sketch`
models for `part.extrude`, `mesh.extrude` and `sheet.base`; drawings are `flat` models for `io.write` DXF/SVG. Lines
and arcs stay exact. Full signatures: `cadforai ops sketch`, `cadforai ops draw`.

```
sketch.create(entities, constraints=[], dims={}, require=any|well) -> status dof free redundant area_mm2 ...
sketch.rect(w_mm, h_mm, center_mm, corner_r_mm) | circle(r_mm) | polygon(points_mm) | slot(length_mm, width_mm)
sketch.path(d, scale) | text(text, size_mm, font) [brep] | from_image(path, mm_per_px, threshold, invert)
sketch.from_section(model, plane) | offset(sketch, distance_mm, join) | fillet(sketch, radius_mm, vertices)
sketch.boolean(a, b, op=union|cut|intersect) | info(sketch) -> loops holes open_ends min_feature_mm dof status
```

Shape ops take `plane=xy|yz|xz|plane:z=5|<model>::plane(<face>)`. A face plane has its origin at the face's
centroid (not the model origin), x along +x on faces parallel to XY, else x = (+z projected on the face) x normal;
y = normal x x as seen from outside, so on a face pointing down y is mirrored.

```
cadforai sketch.create --json - <<'EOF'
{"entities": [{"type": "line", "p0": [0, 0], "p1": [40, 0]}, {"type": "line", "p0": [40, 0], "p1": [40, 20]},
  {"type": "line", "p0": [40, 20], "p1": [0, 20]}, {"type": "line", "p0": [0, 20], "p1": [0, 0]}],
 "constraints": [{"type": "coincident", "refs": ["e0.p1", "e1.p0"]}, {"type": "coincident", "refs": ["e1.p1", "e2.p0"]},
  {"type": "coincident", "refs": ["e2.p1", "e3.p0"]}, {"type": "coincident", "refs": ["e3.p1", "e0.p0"]},
  {"type": "horizontal", "refs": ["e0"]}, {"type": "horizontal", "refs": ["e2"]}, {"type": "vertical", "refs": ["e1"]},
  {"type": "vertical", "refs": ["e3"]}, {"type": "length", "refs": ["e0"], "value_mm": 40},
  {"type": "length", "refs": ["e1"], "value_mm": 20},
  {"type": "fix", "refs": ["e0.p0"], "at_mm": [0, 0]}]}
EOF
-> "well-constrained: dof 0; 1 profile(s), area 800 mm2"
```

PowerShell: the same JSON between `@'` and `'@`, piped to `cadforai sketch.create --json -`.

**Entities:** line `p0 p1`; arc `c r a0_deg a1_deg` (counter-clockwise); circle `c r`; point `p`; polyline `pts
closed`; optional `id` (`e<k>`), `key`, `construction`. Named points: line `p0 p1`, arc `p0 p1 c`, circle `c`,
polyline `p0..p<k>`. **Constraints** `{"type", "refs", "value_mm"|"value_deg"}` (a value may name a `dims` key):
coincident horizontal vertical parallel perpendicular tangent equal concentric symmetric midpoint fix (`at_mm`)
distance (`axis: x|y`) angle radius diameter length on. Drawn coordinates are the start guess.

- `dof` = unknowns - rank(J); `free` names moving entities or points. Contradictions raise `E_SKETCH_CONFLICT`
  naming the set (largest residuals first in `candidates`); `require=well` raises `E_SKETCH_UNDER`; `sketch.info`
  says `inconsistent` instead.
- `model.transform` keeps a sketch constrained, so a dimension can be changed afterwards. Named lengths that a
  constraint uses are scaled, whatever their name, and `at_mm` goes along. Entries that no constraint uses are scaled
  only when the name ends in `_mm`; the summary names the others. When a length and an angle share one name, the length
  gets an entry of its own (`a` -> `a_mm`) and the summary says so. After a mirror the ends of an arc change their names
  (`p0` is `p1`, because arcs run counter-clockwise), the two points of a `distance` along y change places, and the
  angle of a line to +x changes its sign (the summary names it).
- `sketch.info` joins open ends within 1e-6 mm. When straight segments already form exact closed chains,
  distinct crossings can lie closer than this distance. Crossings use the even-odd fill of `mesh.extrude`.
  Each boundary crossing switches between material and empty space.
- Crossings, touches and overlaps give `SKETCH_SELF_INTERSECTION`. Repeated segments count once in a sketch
  and can cancel in a mesh extrusion. If an odd number of edges meet, the fill can be ambiguous. The sketch
  then counts every bounded face of the affected component. Three entities ending at one point give
  `SKETCH_BRANCH`. Trim overlaps and split crossing outlines into simple loops before `part.extrude`.
- Edge keys (rect `n e s w ne nw se sw`, slot `s0 a0 s1 a1`, circle `c`) are kept by offsets, fillets and booleans,
  and name the sides of extrusions (`part.extrude`, `mesh.extrude`: `plate.side[n]`, a corner `plate.side[ne]`) and
  the faces of revolutions (`face[c]`); an entity without a key is named by its id (`side[e0]`).

## Drawings

```
draw.views(model, views=[front,top,right,iso], hidden, scale, gap_mm) -> views(view width_mm height_mm ...)
draw.section(model, plane, hatch_mm) -> area_mm2 regions | dims(target, style) -> dims(kind value_mm at_mm ref)
draw.kerf(target, kerf_mm, layer=CUT) -> area_change_mm2 contours_outer contours_inner area_mm2
```

- Front looks along +y, top along -z, right along -x; first-angle layout. Drawings of `blockb` are saved as
  `blockb-views` / `-section` (sketches `-sketch`), so `blockb` stays the solid. `draw.dims`, `draw.auto_dims` and
  `draw.gdt` save the next version of the drawing in `target`; `draw.sheet` and `draw.kerf` save `<target>-sheet` and
  `<target>-kerf`. `draw.auto_dims` leaves a drawing that it has dimensioned already as it is.
- B-reps: exact hidden-line removal. Meshes: feature edges and silhouettes, hidden per 0.5 mm piece.
- `model.transform scale` changes the size of the part of a drawing: its dimensions state the new lengths, texts keep
  their words, and the thickness of an unfolded sheet is scaled too. To cut the scaled outline from the same plate, pass
  the `thickness_mm` of the plate to `check.laser`. To show the same part at another size, use `scale` of `draw.views`
  or `draw.sheet`.
- Texts stay upright and keep their words when a drawing is turned or mirrored. The hole table of `draw.auto_dims` gives
  the old X and Y then: turn or mirror the part instead and draw it again.
- `draw.kerf`: each contour moves kerf/2 (round corners): contours closer than the kerf overlap
  (`SKETCH_KERF_GAP`), holes narrower than it are left out (`SKETCH_KERF_HOLE_LOST`); open contours are
  `E_GEOM_EMPTY` naming the end.

## Accuracy and limits

- Exact lines and arcs (1e-9 mm); SVG Bezier and elliptical arcs are splines within `tess_tol_mm` (method tess).
  Solver residuals <= 1e-6 mm. Sections exact on B-reps, polygon-exact on meshes; mesh views 0.5 mm.
- `from_section` and `draw.section` state the area of the outline they save. Where a section has a curve that is no arc,
  such as the ellipse of a leaning rod, the outline holds chords within 0.01 mm, and `accuracy.abs_mm2` states what they
  may miss. A face lying in the plane belongs to the section, so at a step the outlines of both sides are united. What
  touches in a point, like two holes side by side, is `E_GEOM_OP_FAILED` on a B-rep when the sketch cannot hold it:
  `measure.section` has the numbers then, and the mesh an outline.
- `from_image`: marching squares, max(`simplify_mm`, `mm_per_px` / 2); bottom-left at (0, 0), +y up.
- An offset whose parts pinch off falls back to polylines (`W_SKETCH_POLYLINE`); a fillet too large is
  `E_GEOM_OP_FAILED` with `retry {radius_mm}`.
- `sketch.create` solves about 100 entities in seconds (time grows ~n^3); use `sketch.polygon`/`path` for large
  outlines. A conflict search stops reducing after 20 s.
- `font=default` is build123d's single-line font (Latin-1); missing characters are `E_PARAM_RANGE`.

## Fit a measured profile

Use [sketch.spline_fit](../ops/sketch.spline_fit.md) with ordered 2D observations in millimetres.
For example, pass this JSON as the parameters of `cad_call` with `op="sketch.spline_fit"`.

```json
{
  "points_mm": [[10,0],[7,7],[0,10],[-7,7],[-10,0],[-7,-7],[0,-10],[7,-7]],
  "tol_mm": 0.01, "closed": true, "plane": "xz", "save_as": "outline"
}
```

Check `max_dev_mm` against the requested tolerance. It measures the largest point-to-curve
distance among the input observations. A curve can overshoot between widely spaced points.
Use `sketch.info` to check loops and crossings before passing the saved revision as
`profile` to `part.extrude`. The B-rep uses the cubic segments. Polygonal profiles and
the display use chords sampled at the finer of the fit and project tessellation tolerances.
`model.transform` moves the segments and the chords. A scale also multiplies the distance
between them, so scale the points before the fit when `mesh.extrude` or a DXF file needs
the tolerance.

Open paths use natural cubic end conditions. A periodic profile has matching position and
tangent across the seam. Repeating the first point is optional for a closed profile.
Consecutive repeats are removed. A straight path reduces to a line with two control points.
The limit is 10,000 observations per call.

## Issue a dimensioned PDF

Start with a saved B-rep or the built-in bracket. Run the calls below with
`cad_call` in one workspace. Pass each returned `models.out` as the next
`target`. This example uses names for a fresh workspace.

| Operation | Parameters |
|---|---|
| [draw.views](../ops/draw.views.md) | `{"model":"fixture:bracket","views":["top","front","right","iso"],"save_as":"plate_views"}` |
| [draw.auto_dims](../ops/draw.auto_dims.md) | `{"model":"fixture:bracket","target":"plate_views@v1","save_as":"sizes"}` |
| [draw.gdt](../ops/draw.gdt.md) | `{"model":"fixture:bracket","target":"sizes@v1","frames":[{"kind":"parallelism","value_mm":0.05,"ref":"plate.end","datums":["plate.start"]}],"save_as":"controls"}` |
| [draw.sheet](../ops/draw.sheet.md) | `{"target":"controls@v1","size":"A3","title":"Mounting plate","save_as":"framed"}` |
| [draw.pdf](../ops/draw.pdf.md) | `{"target":"framed@v1","path":"out/plate.pdf"}` |

Confirm the overall 60 × 40 × 8 mm dimensions, the 10 mm through bore at
X = 15 mm, Y = 0 mm and the four 2 mm corner radii. X and Y are signed
offsets from the middle of the bounding box. The table contains true part
sizes even if the input views have a scale. New projections record their
source revision. A different source requires fresh views.

Automatic coverage is limited to axis-aligned rectangular plates with vertical
through holes and optional rounded vertical corners. Provide a top view or a
matching XY sketch. The operation checks the features and the reconstructed
volume. Check `fully_dimensioned` before using the result. A blind pocket, for
example, still needs manual dimensions. A separate sketch has no source
revision, so compare its geometry with the part as well.

The tolerance table names the controlled faces and assigns letters to planar
datums. It supports flatness, parallelism and cylindrical position. Use
[measure.gdt](measurement-advanced.md#inspect-a-geometric-tolerance) to
evaluate a control. Review the annotation and datum choices before release.
The tool covers a subset of [geometric tolerancing](https://www.iso.org/standard/66777.html).

Choose landscape A4 through A0 using the [A-series paper dimensions](https://www.adobe.com/uk/creativecloud/design/discover/guide-paper-sizes.html).
A sheet includes a border, a title block and the actual scale. Supply a
positive `scale` for a specific ratio, for example 0.5 for 1:2. Automatic
scaling tries 1, 2 and 5 times powers of ten up to 50. It accounts for
the view scale and the space the annotations occupy.

The PDF preserves the framed sheet's size, orientation and scale. Without a
frame it uses portrait A4 or A3, keeps the drawing size if possible and
shrinks oversized content to fit. Inspect `page_mm`, `scale`, `pages` and
`files.out`. Print at actual size. Text uses Windows-1252 characters.
PDF lines, circles, arcs and text are vector objects. Splines use their
stored polylines. Inspect dense annotations and the title block at print
size, especially on reduced sheets.
