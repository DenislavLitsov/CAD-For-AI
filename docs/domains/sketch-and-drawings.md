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
  `blockb-views` / `-section` (sketches `-sketch`), so `blockb` stays the solid.
- B-reps: exact hidden-line removal. Meshes: feature edges and silhouettes, hidden per 0.5 mm piece.
- `draw.kerf`: each contour moves kerf/2 (round corners): contours closer than the kerf overlap
  (`SKETCH_KERF_GAP`), holes narrower than it are left out (`SKETCH_KERF_HOLE_LOST`); open contours are
  `E_GEOM_EMPTY` naming the end.

## Accuracy and limits

- Exact lines and arcs (1e-9 mm); SVG Bezier and elliptical arcs are splines within `tess_tol_mm` (method tess).
  Solver residuals <= 1e-6 mm. Sections exact on B-reps, polygon-exact on meshes; mesh views 0.5 mm.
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

Open paths use natural cubic end conditions. A periodic profile has matching position and
tangent across the seam. Repeating the first point is optional for a closed profile.
Consecutive repeats are removed. A straight path reduces to a line with two control points.
The limit is 10,000 observations per call.

Reserved: `draw.sheet`, `draw.gdt`, `draw.pdf`, `draw.auto_dims`.
