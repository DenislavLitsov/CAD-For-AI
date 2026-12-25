# Troubleshoot unexpected CAD results

Keep the input revision and the full result ID before trying a fix. Change one thing
at a time and repeat the same measurement. This makes it possible to distinguish
a geometry change from a settings change.

## The STL is tiny, huge or surprisingly heavy

Compare `measure.summary.size_mm` with a known dimension. Reimport with the known
unit. A 25.4× scale error becomes a 16,387× volume error. Check `density_g_cm3`
separately. A correct solid volume and density describe a fully solid part.
Use a sliced toolpath to estimate the material in a sparse print.
See [file formats](../domains/io.md) and [measurement units](../concepts/units-and-accuracy.md).

## A round wall measures as flat faces or the angle changes

Look at `kind`, `tris` and the feature type returned by `model.faces`.
A faceted model may approximate the circle too coarsely for a cylinder fit.
Two selected facets measure the angle between those facets. Select the intended
surfaces in a B-rep if available, or compare tessellations at two resolutions.
Keep the reported fit error with any recovered radius.

If `measure.volume` or `measure.mass` rejects a surface, inspect
[measure.topology](../ops/measure.topology.md). Check open and non-manifold edges.
[mesh.repair](../ops/mesh.repair.md) can close holes or rebuild geometry by voxels.
Save repairs under a new name. Limit the hole size, remeasure the part, and check
that intended openings and fine features remain.

## An extrusion is empty or a cut path is doubled

Inspect the sketch before extruding. Confirm the intended outline closes, the
holes lie inside it, and construction lines stay out of cut geometry. If a custom
script creates a polygon, check contour winding and its fill rule. A clockwise loop
can describe a hole in a workflow that expects counterclockwise outer boundaries.

Use [check.laser](../ops/check.laser.md) on the actual cut layer. Check open contours,
duplicate segments, crossings, hole diameters and thin webs. Preserve the original
outline when applying kerf compensation. Compare its area with the compensated
area to verify the direction. See [the laser example](../recipes/laser_box.md).

## A fillet fails or a thin feature disappears

Inspect the selected edges on the latest revision. A split can leave several pieces
where a previous operation had one. A fillet radius that consumes a neighbouring
face may fail locally. Try one edge at a time on a copy, then measure the remaining
wall and confirm that the required radius is still met.

For `W_SLIVERS_REMOVED`, inspect near-coincident boundaries and check the number of
bodies before and after the operation. For `W_LOW_RESOLUTION`, verify the smallest
feature with a finer mesh or a direct section. See [B-rep modelling](../domains/parts-and-sheet-metal.md).

## The model is solid but the neck prints hollow

A geometric section does not determine the deposited paths. Look at the same
location in [the printed core example](../recipes/solid_neck.md). Check walls,
infill, modifiers and the plate transform. Inspect `gcode.coverage` at the
region that carries the load. Report the material profile, toolpath and any
mechanical assumptions separately.

## The slicer reports success but the result changed

Run `cadforai slice.detect` and inspect `slice.config`. Record the executable
version, selected preset, effective settings and placement. Read `files.log`
and the actual G-code. A time estimate can stay unchanged even when extrusion
is missing. [Compare two recorded toolpaths](../recipes/compare_slices.md)
to see this failure.

For `E_TOOL_MISSING`, check the installed program and configured executable.
For `E_SLICE_FILL_GUARD`, inspect the affected layers and section geometry.
A finding `SLICE_NOT_PRINTED` marks a place that is too thin for the printed lines.
Retain the failing inputs before adjusting settings. The
[slicing guide](../domains/slicing.md) explains the checks.

## Windows paths or JSON arguments fail

Run `cadforai ws info` and confirm the workspace. Quote the whole argument
when a relative path contains spaces, for example `"path=parts/mount plate.step"`.
Use forward slashes in JSON paths or escape each backslash. In PowerShell, a
single-quoted here-string avoids quote removal and variable expansion.

```powershell
@'
{"model":"fixture:box:x_mm=10,y_mm=20,z_mm=30","density_g_cm3":2.7}
'@ | cadforai measure.mass --json -
```

If a server refuses a path, check its allowed roots and place the intended input
inside the project. Preserve unrelated directory restrictions.
See [the diagnostic index](../errors.md) for error-specific recovery.
