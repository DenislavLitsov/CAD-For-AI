# Building geometry and printable scale models

Use the `arch` operations for a reproducible plan, solids, openings and a
scaled mesh. All coordinates are millimetres. Z is up. The dimensions are
design inputs. Building code, structural capacity, headroom and access
requirements need separate review.

## Build a room and check its openings

In a fresh workspace, run these calls through `cad_call`. Use the actual
`models.out` returned by each call if the version numbers differ.

| Operation | Parameters |
|---|---|
| [arch.wall](../ops/arch.wall.md) | `{"path_mm":[[0,0],[3000,0],[3000,3000]],"height_mm":2500,"thickness_mm":200,"save_as":"walls"}` |
| [arch.opening](../ops/arch.opening.md) | `{"wall":"walls@v1","at_mm":[-1500,0],"width_mm":900,"height_mm":2100,"save_as":"walls"}` |
| [arch.opening](../ops/arch.opening.md) | `{"wall":"walls@v2","at_mm":[1500,700],"width_mm":1100,"height_mm":1400,"save_as":"walls"}` |
| [arch.slab](../ops/arch.slab.md) | `{"outline_mm":[[0,-150],[3150,-150],[3150,3000],[0,3000]],"thickness_mm":100,"save_as":"floor"}` |
| [asm.create](../ops/asm.create.md) | `{"parts":{"walls":"walls@v3","floor":"floor@v1"},"save_as":"room"}` |
| [arch.scale_for_print](../ops/arch.scale_for_print.md) | `{"model":"room@v1","scale_ratio":0.01,"min_wall_mm":2.4,"save_as":"room_print"}` |

The wall centerline has two 3 m segments with a mitered corner. Its first
solid has a volume of 3,000,000,000 mm³. Repeat the first XY point at the
end of the path for a closed perimeter. Self-intersections and miters that
consume neighboring segments are rejected.

For an opening, `at_mm` gives the distance along the entire centerline from
its midpoint and the sill height from the wall base. Negative distance
moves toward the start. Here the door is centered on segment 0 and the
window on segment 1. Check `center_mm`, `removed_mm3` and `segment`.
Each opening must fit on one clear straight segment. A rectangular
B-rep without wall history uses its longer horizontal axis.

The wall starts at `base_z_mm`. The slab grows down from `top_z_mm`.
Both elevations default to zero. Provide `voids_mm` as a list of interior
polygons for stairwells or shafts.

## Add a stair flight

[arch.stair](../ops/arch.stair.md) takes a total height and the largest
permitted rise in the design. With `total_rise_mm=2800`,
`max_riser_mm=180`, `tread_mm=280` and `width_mm=1000`, the result has
16 equal 175 mm risers and 4,480 mm of run. The solid rises along +X and
extends across +Y. The run includes the upper tread. Check actual floor,
landing and ceiling geometry before placing the flight.

## Prepare a miniature

For a 1:100 model set `scale_ratio=0.01`. The example above adjusts two
wall segments and the slab to 2.4 mm. The walls retain their centerline
and openings. The slab grows downward so the floor level stays fixed.
Review the `parts` table to see how each component was treated.

- `uniform` keeps the proportional scale.
- `centerlines` rebuilds an unchanged architectural wall around its original path.
- `floor` increases slab depth while keeping the top elevation.
- `section` expands narrow oriented extents about the center. This also
  works on simple imported wall solids.
- `dilation` adds material to resolve remaining thin features. It can
  narrow openings, join parts or change dimensions. Inspect every affected
  region. The count reports adjusted components for generic geometry.

The final wall minimum is sampled. A value at the exact limit can be marked
near. Allow margin for your printer. Call `check.solid` and `check.fdm` on
the result, then `io.write` to STL with `sidecar=false` and `io.read`.
The example measures 31.5 × 31.5 × 27.4 mm after export. Check the
door and window with `measure.section` at Z = 10 mm and Z = 23 mm.
Review gaps, attached bodies and the [slice](slicing.md) before printing.

## Import building information

[io.ifc](../ops/io.ifc.md) and `io.read` accept IFC2X3 and IFC4 STEP files
with the `ifc` extra installed. Use `cadforai doctor` to check availability.
The reader uses [IfcOpenShell geometry processing](https://docs.ifcopenshell.org/ifcopenshell-python/geometry_processing.html)
and [project units](https://docs.ifcopenshell.org/autoapi/ifcopenshell/util/unit/index.html).
It creates an assembly with a placed mesh for each supported physical
element. The `parts` table retains part keys, original global identifiers,
types, element names, storey names, triangle counts and enclosed volumes.

Inspect the `skipped` table and the verdict. Missing bodies and unsupported
geometry can produce an incomplete assembly. Each element is a valid solid:
a mirrored copy counts like any other, bodies of one element that overlap are
united, and one that is written inside out is turned round.
`W_BODIES_FAULTY` names such elements
([the rule for bodies](io.md#files-with-several-bodies)). The summed volumes
still count elements that overlap each other individually. Verify the unit
scale and storey placement against a known dimension. Use `asm.bom` with an explicit material only
when it is appropriate for the elements. Material assignments, spaces,
semantic relationships and drawing annotations are outside this geometry
import. For scale printing, work in subsets of up to 256 components.
