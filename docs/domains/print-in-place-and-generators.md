---
package: WP-print
tier: P1
---
# Print-in-place joints, FDM preparation and part generators

Hinges and swivels that print assembled, fit gauges, first-layer relief, solid-infill zones, orientation, bed
placement, plate packing, and generated vessels, brackets and enclosures, as numbers and labelled models.

## Ops

```
print.pip_hinge(origin_mm, axis=+x, knuckles, pin_r_mm=2, fit_radial_mm, fit_face_mm, fit_bridge_mm, stop_deg, printer)
    -> knuckles radial_gap_mm face_gap_mm min_gap_mm range_min_deg range_max_deg stop_z_mm knuckle_r_mm joint
       models.out add_a cut_a add_b cut_b zone
print.pip_swivel(at_mm, heading_deg=0, scale=1, fit_radial_mm, fit_face_mm, stop_deg=30, printer)
    -> neck_r_mm ring_gap_mm min_gap_mm stop_deg ring_span_mm ring_r_mm ring_h_mm joint       models as pip_hinge
print.fit_gauge(fits_mm=[0.2..0.5], kind=pin|slot|hinge) -> fits (fit_mm gap_mm x_mm) samples   models.out
print.relieve_first_layer(model, depth_mm=0.4, inset_mm=depth, printer)
    -> relieved_area_mm2 layers kept (x_mm y_mm width_mm area_mm2 layer) volume_mm3
print.zones(model, source=intents|tags|auto, tags=[], grow_mm=0.15, reach_mm=4, printer)
    -> zones (name role direction_deg volume_mm3)                     models.zone_<name>
print.orient(model, printer, candidates=auto|faces, top_k=3)
    -> rows (rotation_deg overhang_mm2 support_est_mm3 height_mm bed_contact_mm2 islands)
print.place(model, printer, rotate_deg=0, at_mm=bed centre) -> fits_bed plate_transform bbox_min_mm bbox_max_mm
print.split_for_bed(model, printer, joint=flat|dowel, dowel_mm=3, clearance_mm=0.15)
    -> parts cuts pieces bodies pins
print.support_blocker(model, region) -> zones volume_mm3                models.zone_1 ...
print.arrange(models, printer, gap_mm=5, rotate=true) -> plates placed (model plate x_mm y_mm rotation_deg)
    utilisation_ratio                                                 models.plate<k> (assemblies)
gen.vessel(mid_radius_mm, height_mm, wall_mm, floor_mm, twist_deg=0, lip=round|flat, layer_mm=0.2)
    -> wall_width_min_mm wall_width_max_mm capacity_ml volume_mm3
gen.hinge_box(inner_mm, wall_mm=2, printer) -> outer_mm closed_size_mm print_size_mm joint pin_gap_mm
gen.knob(d_mm, h_mm, shaft_d_mm, grip=none|knurl|flutes) -> bore_mm grip_depth_mm min_wall_mm
gen.cable_clip(cable_d_mm, wall_mm=1.5, width_mm=8, clearance_mm=0.2) -> inner_d_mm opening_mm mount_d_mm
gen.grid_bin(units_x, units_y, units_z, grid_mm=42, height_unit_mm=7, clearance_mm=0.5) -> outer_mm inner_mm feet
gen.bracket(kind=L|T|corner, thickness_mm=3, leg_a_mm=30, leg_b_mm=40, width_mm=20, holes=M4, fillet_mm=2,
            hole_fit=fine|medium|coarse, seat_d_mm=None)
    -> volume_mm3 holes hole_d_mm hole_locations seat_limit_mm edge_margin_mm   [brep]
gen.enclosure(inner_mm, wall_mm=2, lid=screw|snap|slide, fastener=M3, corner_r_mm=2, clearance_mm=0.2,
              lift_mm=None, gap_variation_mm=None)
    -> outer_mm volume_mm3 lid_gap_mm lid_engagement_mm tap_depth_mm lid_joint lid_travel_mm
       base_min_wall_mm base_volume_mm3 lid_volume_mm3   models.base lid out (assembly)
```

## Split a large print and align the pieces

[print.split_for_bed](../ops/print.split_for_bed.md) tests the selected printer's rectangular
bed and build height. It tries a turn around Z before cutting. For an oversized part it searches
equal-spaced XYZ grids in order of increasing cut-plane count, trying the longer axis first on
ties. Limits are 128 pieces and 256 candidate grids. This search excludes diagonal cuts, tilted
printing orientations, brim and support clearances. Reorient first when the Z direction matters.

```sh
cadforai print.split_for_bed 'model=fixture:box:x_mm=400,y_mm=40,z_mm=10' joint=dowel dowel_mm=3 clearance_mm=0.15
```

In the default profile a single plane at X = 0 divides the bar into two 200 mm lengths.
Each part retains its assembly coordinates. For each row of `data.pieces`, resolve the model
key in `models` and pass the pinned reference and `rotate_deg` to `print.place` or `slice.run`.
The pieces fit individually. Arrange them on separate plates when necessary.

Flat joints conserve volume. With dowels the operation checks the space available on both sides
of each cut before drilling. The default socket diameter is 3.3 mm for a 3 mm pin. The gap
parameter is radial. Socket depth is 1.5 times the pin diameter. `data.pins` lists the two
neighbours, insertion axis, centre, pin length, diameter, hole depth and clearance. Print each
`models.pinN` separately. `volume_mm3` excludes pins and subtracts `socket_volume_mm3`.
Measure a fit coupon before gluing. A thin or interrupted wall can require smaller pins or flat joints.

A cut can leave several loose bodies in one part, such as the two legs of a U. `data.bodies` counts them
per part in the order of `data.pieces`, and `W_PRINT_LOOSE_BODIES` names the parts. Every body gets its own
two dowels, placed far apart so that the joint cannot turn. Read the warnings before printing:
`W_PRINT_ONE_DOWEL` names joints with room for one dowel only, and `W_PRINT_NO_DOWEL` names joints without
any. When a whole cut has no room for a dowel, the call fails and gives the place. Walls that slant away
behind the cut leave little room, so turn a slim bar parallel to an axis first, or use smaller dowels. A cut
that only passes between separate solids needs none, and the summary says so.

For [support blockers](slicing.md#exclude-supports-in-a-selected-region), keep each zone with
its input revision and review the resulting toolpath before printing.

## Make a hinged box

[gen.hinge_box](../ops/gen.hinge_box.md) builds two connected trays, each attached to
its own knuckles. It calls `print.pip_hinge` for the opposed pins, pockets, gaps and
reinforcement intent. The viewer groups hinge construction models under **Construction steps**.

| Output | Use |
|---|---|
| `models.out` | Flat print containing two separate moving bodies. Export together or call `slice.run` with `zones="intents"`. |
| `models.assembly` | Closed-home assembly. Choose it in the viewer, then move the **lid open** control from 0 to 180 degrees. |
| `models.base` | Tray carrying the outer knuckles and pins, in the printed position. |
| `models.lid` | Tray carrying the centre knuckle and sockets, in the printed position. |

```sh
cadforai gen.hinge_box 'inner_mm=[50,30,20]' wall_mm=2 save_as=case
cadforai asm.interference asm=case-assembly@v1 'pose={"lid_open":90}'
cadforai asm.sweep asm=case-assembly@v1 joint=lid_open
cadforai print.place model=case@v1
```

In a new project the example has a 54 × 34 × 24 mm tray envelope. Use `closed_size_mm`
for the clearance needed behind the hinge and `print_size_mm` for bed layout. Both trays
have the same depth and the rim has a clearance gap. There is no latch or liquid seal.
Use pinned references from the actual response if those names already exist.

Check `min_gap_mm`, `min_gap_lower_mm`, `max_overlap_mm3` and `unresolved_intervals`
from the sweep. The printed model carries separate checks for pin clearance, empty layers
above the pins and reinforcement. A resolved `W_INTENT_LOST` for the individual trays
records that a single tray cannot check the gap between two parts. Run the print checks
on the full `models.out` reference. Supply the actual sliced toolpath as `gcode` to
`check.intent` for the last check. Use `gcode.coverage` to examine both fill and direction.
Small layers near a pin tip can have high fill with too few lines along the pin.
Treat failed checks as open manufacturing issues. Verify the fit on a physical gauge
before relying on the hinge.

## Make a clip, storage bin or knob

```sh
cadforai gen.cable_clip cable_d_mm=6 clearance_mm=0.2 save_as=clip
cadforai gen.grid_bin units_x=2 units_y=1 units_z=3 save_as=bin
cadforai gen.knob d_mm=20 h_mm=10 shaft_d_mm=6 grip=knurl save_as=dial
```

- [gen.cable_clip](../ops/gen.cable_clip.md) makes a slotted ring and an offset screw foot.
  The example fits a nominal 6.4 mm diameter around the cable and has a 4.8 mm entry throat.
  The cable runs along Y. Check `mount_center_mm` and `mount_d_mm` for mounting.
  Material, print direction and repeated flexing affect retention.
- [gen.grid_bin](../ops/gen.grid_bin.md) makes an open tray with rounded walls and tapered feet.
  The example measures 83.5 × 41.5 × 21 mm. Clearance is subtracted once per horizontal dimension.
  Check `inner_mm` for space above the floor. Match the generic feet to your own grid.
- [gen.knob](../ops/gen.knob.md) creates a vertical through bore with a plain, diamond-knurled or
  axially fluted outer surface. Include the intended fit in `shaft_d_mm`. Check the reported
  wall between the bore and the deepest grip before printing. There is no set screw.

## Build a separate hinge

```
cadforai print.pip_hinge 'origin_mm=[0,0,4]' 'knuckles=[{"length_mm":8,"part":"a"},{"length_mm":8,"part":"b"},{"length_mm":8,"part":"a"}]' feature=hinge1   # bash
@'
{"origin_mm": [0, 0, 4], "knuckles": [{"length_mm": 8, "part": "a"}, {"length_mm": 8, "part": "b"},
 {"length_mm": 8, "part": "a"}], "feature": "hinge1"}
'@ | cadforai print.pip_hinge --json -                                                       # PowerShell
cadforai check.intent model=hinge1                 # its intents
cadforai print.zones model=plate source=auto       # zones for sparse necks
```

Build each part as (body - cut) + add, put both into an assembly with the returned joint and run both checks:

```python
from cad_for_ai import call

knuckles = [{"length_mm": 8, "part": p} for p in "aba"]
hinge = call("print.pip_hinge", origin_mm=[0, 0, 4], knuckles=knuckles, stop_deg=30, feature="hinge1", save_as="hinge1")
parts = {}
for part, y in (("a", 0), ("b", -25)):  # a lies on +w = z x axis, the side that part b folds towards
    body = call("mesh.primitive", shape="box", size_mm=[24, 25, 4], center=False).models["out"]
    body = call("model.transform", model=body, translate_mm=[0, y, 0]).models["out"]
    body = call("mesh.boolean", a=body, b=hinge.models["cut_" + part], op="cut").models["out"]
    body = call("mesh.boolean", a=body, b=hinge.models["add_" + part], op="union", save_as="leaf_" + part)
    parts[part] = body.models["out"]
call("asm.create", parts=parts, joints=[hinge.data["joint"]], save_as="moving")
call("mesh.boolean", a=parts["a"], b=parts["b"], op="union", save_as="plate")
print(call("check.intent", model="hinge1", asm="moving").summary)
print(call("check.fdm", model="plate").summary)
```

Three requirements pass, and the solid zone of the pins stays unchecked until there is a toolpath. `check.fdm` fails
nothing. It warns about the hollow neck between the pockets and about knuckles that stand close to each other on the
first layer, for which there is [print.relieve_first_layer](../ops/print.relieve_first_layer.md).

The cuts clear the knuckles only. Bodies that are longer than the row of knuckles need a gap of their own beside it.
Without one they print as one piece there, and the stop requirement fails at 0 deg. The reply of the joint holds what
else the bodies have to respect:

| Read | Meaning |
|---|---|
| `min_gap_mm` | The smallest gap in the joint as printed. The nearer a stop is to the printed pose, the closer its two faces stand on the bed. What is closer than the printer's `fit.pip_radial_mm` fuses: `W_PRINT_PIP_FUSE` names the smallest `stop_deg` that works, 14.2 deg for the hinge above and 3.2 deg for the swivel. |
| `stop_z_mm` | The heights between which part b lands on part a's body. A body that ends below the first one is passed over: with an axis at 4 mm and a stop at 30 deg it has to be higher than 2.44 mm, at 45 deg higher than 3.86 mm. The higher it reaches, up to the second one, the larger the face that takes the load. The stop requirement says the same seen from the axis, so it stays true when the hinge is moved: "part a's top must be < 1.56 mm below the axis, on the side b folds to". |
| `range_min_deg`, `range_max_deg` | A hinge stops on one side only, so with `stop_deg=30` its range is -180 to 30 deg. Other parts have to hold it the other way. Bodies higher than the axis meet earlier. With a 12 mm body beside a 4 mm leaf `asm.sweep` over the joint fails, and with it the motion in `report.card`: they overlap "between -180 and -90 deg". Pass the joint with the range that is left, `{**joint, "range_deg": [-89, 30]}`. |
| `ring_span_mm` | Over the tongue's slot the swivel's ring starts in the air. The gap below should take the sag of up to 1.22 times the printer's `bridge_max_mm`, an estimate: sag grows with the square of the span. The default spans 12.0 mm of 12.2 mm. A wider swing or a larger scale warns with `W_PRINT_PIP_BRIDGE`. Powder and resin hold the ring, so their printers get no warning. `check.fdm` lists every bridge above `bridge_max_mm`, this one too. |

## How it works

- **Joints.** Part p = (body - cut_p) + add_p; fits default to the printer's `fit.pip_*_mm`. `models.out` (add_a +
  add_b) carries `<feature>_clearance`, `_z_gap_layers`, `_stop` (the swivel also `_stop_minus` for the other side) and
  `_solid_zone`; `data.joint` feeds `asm.create`.
- **Layers.** Where one part prints over the other, two layers have to stay empty. Over a 45 deg face a gap is 1.41
  times as high as it is wide, so 0.35 mm are enough for layers up to 0.247 mm. A profile with thicker layers gets
  wider fits (0.40 mm for 0.28 mm layers), and the summary says so. A fit given in the call stays, with a warning. The
  face gap of a hinge counts only with a stop: a body of part a that is higher than the knuckles follows their round
  tops then. Printers for powder and resin have no such rule.
- **Hinge.** Horizontal axis, axis height >= `knuckle_r_mm`; a knuckle without `start_mm` follows the previous one.
  45 deg pyramid pins in pockets `fit_radial` off their facets, `fit_bridge` over them: no face over air is flatter
  than 45 deg. A pin must reach max(2.5 nozzles, `fit_radial`) into its b knuckle (else a retry closes the gaps).
  A stop lands the knuckle on part a's body, on the +w = z x axis side for stop > 0. The other way the hinge is free.
- **Swivel.** A headed pin (neck r 2.5 mm x `scale`) in a ring with a 45 deg roof, a tongue through a slot; sizes
  follow from the neck, fits, nozzle and layer; too small a scale is refused with the least one.
- **Zones.** Each face group's hull grown `reach_mm` + `grow_mm` all round (what `gcode.coverage` measures);
  `auto` grows `check.fdm`'s `FDM_SPARSE_CORE` necks; `tags` need `source=tags`.
- **Orient.** Axis directions and the largest planar faces down, on exact layer sections: overhang (a 45 deg chamfer
  raises none), support = steep area x height over what is below, islands.
- **Place, arrange.** Footprint centre to the plate point, lowest point to z 0; `FDM_BED_FIT` carries a fix.
  Shelves of rectangles `gap_mm` apart and `gap_mm`/2 inside the bed's edges, a new plate when full. A part takes its
  smallest rectangle that fits. A bar longer than the bed is turned as far as it takes to fit. Repeated models are
  numbered (`leg`, `leg_2`), skipping names that other models already have.
- **Fit gauge.** The plate of pins or slots has a cut corner at the smallest fit. Hinge samples come off the bed one by
  one and carry 1, 2, 3 ... notches in the edge of one leaf, counted from the smallest fit.
- **First-layer relief.** Stepped 45 deg chamfer along each layer's own outline. Walls, ribs, pins and webs that would
  keep less than one line stay at full width. `kept` lists them, `W_PRINT_RELIEF_REDUCED` names the largest `inset_mm`
  that relieves them too. Their elephant foot stays: trim it by hand, or repeat with that inset on the part before the
  relief. The warning names its version (`model=bracket@v1`), because a second relief of the same part adds to the first.
- **Vessel.** Rings of the wall centre `r(theta, z)` (an expression, `"30"` for a cylinder, or `[[z_mm, r_mm]]`)
  offset +-wall/2 in their plane; columns from a 0.002 mm chord tolerance; capacity exact for the mesh.
- **Generators** call `part.*` and `std.hole_spec`; steps save as `<feature>_tmp_*`. Bracket holes keep 1 mm to
  every edge. Enclosures: square corner posts, `corner_r_mm` <= wall, the lid printed face down; the intents
  `_clearance` and `_min_wall` (thinnest designed wall - 0.025) pass `check.intent`.

## Verify generated parts before fabrication

Start with `gen.bracket` for an L, T or gusseted corner bracket. Inspect the clearance
diameter `hole_d_mm` and the `hole_locations` table. Each row gives the selected
face and the hole centre in model coordinates. A T bracket has only half of the
flange width left on either side of the web. The generator rejects a fillet that
would consume either side and returns a suggested smaller radius. Check hole
clearance separately if you change the fillet.

Choose `hole_fit` from the same three series as `std.hole_spec`. The default
is `medium`. To reserve a washer or head footprint, set `seat_d_mm` to its
outside diameter. This leaves the clearance bore unchanged and requires 1 mm
around the seating disk. Check `seat_limit_mm` for the limiting diameter and
`edge_margin_mm` for the remaining material. A 3 mm gusset in a 28 mm wide
corner bracket leaves room for a 9 mm seat. Tool access, clamping, load and
the actual fastener fit still need independent checks.

For an enclosure, preserve all three output references. `models.out` positions the
parts together. `models.base` and `models.lid` are separate parts for inspection,
export and print-bed preparation. Check the fit independently with
`asm.interference` on the closed assembly and review its intents with `check.intent`.
Place the parts on a bed using `print.plate` or the viewer's **Prepare** action.

For a screw lid, pass `lift_mm` to visualize removal **after taking out the screws**.
The default keeps it fastened. Replay the returned `lid_joint` from zero to
`lid_travel_mm`. A snap lid stays fixed because release requires deformation.

```json
{"op":"gen.enclosure","params":{"inner_mm":[50,30,20],"lid":"screw","lift_mm":10,
 "gap_variation_mm":0.1,"save_as":"housing"}}
```

In this example, use `asm.interference` with the returned assembly and
`pose={"lid_lift":10}`. The bottom of the 4 mm lip clears the rim plane by
6 mm. `withdrawal_margin_mm` measures axial clearance. The closest surface
distance may differ. The closed assembly can have intended contact.

`gap_variation_mm` is the combined variation in a one-sided gap. Use the
lower end of `lid_gap_range_mm` to check for binding and the upper end to check
for lost slide or snap engagement. Both quantities must stay strictly positive.
For a 0.4 mm snap gap with 0.15 mm variation, the high end exceeds the 0.5 mm
bead reach. The generated nominal model still exists but the fit check fails.
Measure the actual printer and material variation before choosing these inputs.

| Lid | Dimensions to review |
| --- | --- |
| Screw | `tap_depth_mm` gives the cylindrical depth. The conical drill point also needs space above the floor. The generator checks both this space and the clearance holes in the lid. It requires space for at least 1 mm of cylindrical depth. Select an actual fastener and check thread engagement separately. |
| Snap | `lid_engagement_mm` is the 0.5 mm bead radius less `clearance_mm`. The bead must extend past the inner wall. |
| Slide | Engagement on each side equals half the wall thickness less the clearance. The slot must also leave room for the floor and part of the track. |

For screw lids, `data.fastener_pattern` lists each entry point on the base in
assembly coordinates, the tap drill diameter and the clearance diameter in the
lid. The lid is stored in its print orientation. Apply its assembly placement
before comparing hole axes. Read `tap_depth_mm` separately from the tip length.

### Replay a sliding lid

The sliding assembly has one prismatic joint named `lid_slide`. At zero the
plate is seated. Increasing the reading moves the lid through the +X opening.
At `lid_travel_mm` its trailing edge has cleared the outer face by the requested
clearance. The screw and snap variants have no free slide joint.

```python
from cad_for_ai import call

box = call("gen.enclosure", inner_mm=[50, 30, 20], lid="slide", clearance_mm=0.2, save_as="case")
end = box.unwrap().data["lid_travel_mm"]
assert end == 52
assembly = box.models["out"]
for position in (0, end / 2, end):
    run = call("asm.interference", asm=assembly, pose={"lid_slide": position}).unwrap()
    assert run.data["max_overlap_mm3"] == 0
    print(position, run.data["min_gap_mm"])
travel = call("asm.sweep", asm=assembly, joint="lid_slide", min_gap_mm=0.1, refine=False)
print(travel.verdict, travel.data["min_gap_mm"], travel.data["unresolved_intervals"])
```

Use a new project for this example. The nominal minimum gap is 0.2 mm.
Check the sampling bounds, warnings and measured pose before reporting the
result. This describes rigid movement of the generated geometry. Printing,
friction and physical tolerances require separate tests. In the viewer, choose
the assembly under **Models** and use **Details → Motion → lid slide**.

For a snap enclosure with 2 mm walls and 0.2 mm clearance, expect 0.3 mm engagement per side
and 1.5 mm behind each groove. These are geometric values. They cannot establish snap force,
friction, fatigue life or production variation. Check `base_volume_mm3 + lid_volume_mm3`
against `volume_mm3` using full precision. When exporting, reopen the files and confirm
scale, volume and closed-body count. STL files require an explicit millimetre assumption.

## Accuracy and limits

- Joint gaps are polygon-exact; clearance intents ask for the gap less the facet loss and 0.002 mm.
- Swivel cuts reach 40 neck radii from the axis; hinge stops within 90 deg (overhang warning past 45).
- `min_gap_mm` of a small stop is exact to 0.001 mm and never larger than the solids' own gap.
- Orientation resolution is one layer; support is an estimate. Brackets and enclosures need B-rep.
