# Frame members, pipe routes and PCB outlines

Use these operations for stock lengths, a three-dimensional route, or a
mechanical envelope for a board. Each example is an input object for
`cad_call`. Read the returned reference before continuing. Use the same
workspace for every step and pass units explicitly if your design uses
something other than millimetres.

## Make a frame member and cut list

Call [frame.member](../ops/frame.member.md).

```json
{
  "path_mm":[[0,0,0],[1000,0,0],[1000,200,0]],
  "profile":"square_tube_20x20x2",
  "material":"material:steel_generic",
  "save_as":"rail"
}
```

The square tube has 144 mm² of metal. The two segments total 1,200 mm
along the section centroid. At 7.85 g/cm³ this gives 1,356.48 g.
The ends facing each other at the 90° turn have 45° miters. Both free
ends are square. The `cuts` table lists each span and both angles,
measured from a square cut. Inspect `cut_angles_deg` in segment order.
The member is one swept B-rep. Export STEP, reopen the file and verify
`measure.mass` with the same material.

Choose `roll_deg` for the first section's rotation about the positive
path tangent. The section's height axis follows the projected world Z
axis, or world Y when the path is vertical. Use an open path. Check for
reversals, short legs, interference and overlapping cuts. Saw kerf, waste,
fasteners, weld allowances, load capacity and commercial fillet radii
need separate allowance or measurement.

The same section definitions are available for [standard stock](standard-parts-and-fits.md#stock-lengths-and-mass).
Examples include `square20`, `rect40x20`, `box30x20x2`, `round16`,
`tube20x2`, `angle30x20x2`, `channel25x40x3` and `i30x60x3x4`.
Use the dimensions of the actual stock.

## Calculate a bent pipe or cable path

Call [route.pipe](../ops/route.pipe.md).

```json
{
  "points_mm":[[0,0,0],[100,0,0],[100,100,0]],
  "od_mm":10,
  "bend_r_mm":20,
  "wall_mm":1,
  "save_as":"tube"
}
```

Each corner consumes a setback of radius × tan(turn / 2) on both straight
legs. The centerline gains a circular arc of radius × turn in radians.
This route has 160 mm of straight spans and 10π mm of arc, totaling
191.41593 mm. The bend-radius to outside-diameter ratio is 2. Check
`arcs` for each center, angle and setback. A straight route has no bend
ratio. Tangencies may touch. Overlapping bends and intersecting pipe walls
are rejected.

The solid envelope is suitable for cable or hose clearance checks.
Specify `wall_mm` for a through bore. The length is analytic and
`volume_mm3` measures the tessellated mesh. Decrease `tol_mm` for finer
surface chords. Use `check.solid`, export STL or 3MF and measure the
reopened model. Verify the actual tubing or cable's minimum bend radius,
end fittings, wall deformation and clearances separately.

## Make a mechanical board envelope

Call [ecad.board_outline](../ops/ecad.board_outline.md) with
`{"path":"controller.kicad_pcb","save_as":"board_profile"}`.
Supply the actual local board file. The packaged example
`board_100x80.kicad_pcb` uses a 100 × 80 mm board with four 3.2 mm holes.
Run `meta.validation(op="ecad.board_outline")` for a disposable replay.

1. Inspect `area_mm2`, `holes`, `outline_mm` and `thickness_mm`. The
   example has 7,967.83 mm² net area. The reported outline is a polyline
   representation. The saved sketch retains exact circular and arc entities.
2. Run `sketch.info` on the saved sketch. Check hole locations against the
   enclosure frame. Source XY coordinates are retained by default.
   `flip_y=true` reflects them about the X axis.
3. Pass the sketch as `profile` to `part.extrude`, using the actual
   `distance_mm`. If thickness is absent, obtain it from the board
   specification. For the 1.6 mm example the volume is 12,748.53 mm³.
4. Save STEP, reopen and run `measure.features`. Check the hole count
   and diameters before placing standoffs.

KiCad inputs use [Edge.Cuts and footprint geometry](https://dev-docs.kicad.org/en/file-formats/sexpr-intro/).
Supported edges include lines, rectangles, polygons, arcs, circles and
cubic curves. Cubic edges are converted to chords with a 0.01 mm target.
`include_drills` includes pad drills and oblong slots by default.
`include_vias` includes explicitly sized via drills when enabled. Duplicate
circles at the same center and diameter count once.

[IDF 3 board files](https://www.simplifiedsolutionsinc.com/images/idf_v30_spec.pdf)
use the board outline and optional drilled-hole section, in MM or THOU.
The importer expects one closed perimeter and disjoint interior openings.
The sketch omits copper, component bodies and keepouts. Verify connector
placement and component heights before sizing the housing.
