# CNC toolpaths and local NC verification

Use these operations for a three-axis planning study with the cutter approaching
from +Z. They run locally. No controller connection or machine command is involved.
For extrusion printers use [gcode.read](gcode-twin.md) and [slice.run](slicing.md).

**Before machining**, verify the specific controller, fixture, work offset, stock,
clearances, tool geometry, spindle direction, feeds and entry strategy in an
independent simulator. Readback checks the planned motion. It cannot establish
that the machine can execute the job safely.

## Generate and check a path over MCP

Start each task with `cad_find` and inspect the operation's `cad_describe` schema.
The following example uses illustrative preview settings in a fresh workspace.
Pass the actual `models.out` from the first call as `toolpath` to the second.

| Operation | Parameters |
|---|---|
| [cam.face](../ops/cam.face.md) | `{"model":"fixture:box:x_mm=50,y_mm=50,z_mm=10","tool":"tool:endmill_6","stepover_mm":5,"depth_mm":0.5,"save_as":"facing"}` |
| [cam.post](../ops/cam.post.md) | `{"toolpath":"facing@v1","controller":"grbl","path":"out/facing.nc"}` |
| [cam.read](../ops/cam.read.md) | `{"path":"out/facing.nc","dialect":"auto","save_as":"readback"}` |

Expect 10 passes and `coverage_ratio=1`. Record the model revision, tool profile,
depth, `levels`, `safe_z_mm`, `preview`, motion count and both lengths.
Check `readback_max_error_mm` and compare the imported move count and feed
time with the source. Use `cad_show` for unrounded measurements. To estimate
a lower bound on machine time cost, pass the readback `time_s` with its unit
to [cost.cnc](manufacturing-costs.md#price-machining-time), for example
`time_h="72.5 s"`. Add rapid travel, handling and stops separately.

## Select the geometry

| Operation | Geometry and path | Evidence to inspect |
|---|---|---|
| [cam.face](../ops/cam.face.md) | Parallel X passes across the bounding extent of the uppermost XY faces | number of passes, covered area fraction, overtravel past the edges |
| [cam.pocket](../ops/cam.pocket.md) | One horizontal top face, raster inside the cutter offset and a perimeter pass around reachable walls and islands | removed stock volume, uncut area, minimum wall distance |
| [cam.contour](../ops/cam.contour.md) | Outer XY silhouette, offset outside or inside by the cutter radius | profile distance across levels, toolpath extents and uncut area |
| [cam.drill](../ops/cam.drill.md) | Matching vertical cylindrical walls open at the top | each center, through status, tip allowance and maximum programmed depth |

The milling operations require a flat end mill. Set `stepdown_mm` to divide
the requested depth into levels. The default takes one level. Positive
`stepover_mm` cannot exceed the cutter diameter. A pocket of 20 × 20 × 5 mm
with a 6 mm end mill leaves 3 mm corner radii. Its nominal removed volume
is about 1,961.37 mm³. The operation intersects the swept cutter extrusion
with the stock. Round offsets use polygonal chords. The reported contour
`path_length_mm` excludes approaches. `cut_length_mm` includes feed entries.

Read `uncut_area_mm2` after a pocket or a contour. A round cutter leaves a little in
every inner corner, 7.73 mm² in the four corners of that pocket. This is normal and
gives no warning. A slot, a gap between two bodies or a row of teeth that is narrower
than the cutter stays uncut. Then the verdict is `warn`, and `CAM_UNCUT` gives the
place and size of each such spot. Run it again there with a smaller cutter. A `pass`
says only that the cutter reaches everything else. `cam.face` and `cam.drill` have no
such check and return no verdict.

For a drilling example use `model="fixture:drill_plate"`,
`holes="faces(type=cyl)"` and `tool="tool:drill_5"`. The tip reaches
11.502 mm below the top of the 10 mm plate. Through status requires the
cylinder to reach the stock bottom. A blind bore stops the tip at the end
of its cylindrical wall. Review stepped bores and side openings separately.

Each generated job starts at the program origin and first retracts along Z.
It uses a clearance plane above the part for transfers and retracts between
paths. Account for clamps and holders. Supply a suitable `feed_mm_s`,
`plunge_mm_s` for milling, and `spindle_rpm` based on your tooling and
process. Missing settings produce `W_ESTIMATE` and a preview marker. With
no spindle speed the file omits spindle start. A supplied positive speed
requests clockwise rotation. Default preview rates serve only to illustrate
path time. The operations do not compensate for runout, fixture geometry,
tool deflection or machine dynamics.

## Turn or mirror a path

[model.transform](../ops/model.transform.md) turns a path about Z and mirrors it in X or Y,
for example to run an imported program on a part that lies the other way round:
`{"model":"readback@v1","rotate_deg":[0,0,90],"save_as":"turned"}`. The centres of arcs
turn with the path. A mirror swaps G2 and G3 as well.

- A mirrored path cuts the other way round. Climb milling becomes conventional milling,
  because the spindle keeps its sense. The reply says so. Plan the path on a mirrored part
  instead when the direction of the cut matters.
- `cam.post` refuses a path that does not start at the work origin. Turn and mirror the path
  about the origin, without `about_mm` and `translate_mm`. To shift the job, set the origin on
  the machine or move the part before making the path. The refusal names the place: a path
  that was mirrored about x = 30 starts at (60, 0, 0). Mirror it about x = 0 instead and set
  the origin of the machine at (60, 0, 0).

## NC file subset

The reader tracks millimetres or inches, absolute or incremental positions,
units per minute, linear rapid and feed moves, and XY arcs with I/J or signed R.
A Z change on an arc contributes to helical length. Native arcs retain their
center offsets and sweep. Coordinates start at zero. Time excludes rapid
travel, acceleration, spindle ramp and tool changes.

The postprocessor uses absolute millimetres, the XY plane and incremental
arc-center offsets. It emits single-tool files for `grbl`, `linuxcnc` or
`fanuc`. The latter uses a program-number wrapper. Review controller-specific
settings against the [GRBL supported commands](https://github.com/gnea/grbl/blob/master/README.md),
[LinuxCNC G-code reference](https://linuxcnc.org/docs/stable/html/gcode/g-code.html)
or the applicable machine manual. The [EMCO FANUC 21 training reference](https://www.emco-world.com/fileadmin/user_upload/_Group/pics_products/Training_Software/software_manuals/Fanuc_21/Fanuc21MB_EN_C.pdf)
is an example of a specific controller family.

The reader can identify files written by this postprocessor. Ambiguous
programs are labeled `generic`. It rejects unsupported motion, macros, offsets
that change the coordinate frame, canned cycles and other planes. Review
`E_GCODE_PARSE` at the reported line. Coolant or tool-change commands can
be inspected for motion time but prevent reposting. Postprocessing checks
the actual output bytes, endpoints, feeds, motion types, tool and spindle
state. It is not a full controller emulator. Use at most 250,000 moves and
32 MiB of UTF-8 input.
