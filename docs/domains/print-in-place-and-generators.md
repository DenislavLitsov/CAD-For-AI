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
    -> knuckles radial_gap_mm face_gap_mm range_min_deg range_max_deg knuckle_r_mm joint
       models.out add_a cut_a add_b cut_b zone
print.pip_swivel(at_mm, heading_deg=0, scale=1, fit_radial_mm, fit_face_mm, stop_deg=30, printer)
    -> neck_r_mm ring_gap_mm stop_deg ring_r_mm ring_h_mm joint       models as pip_hinge
print.fit_gauge(fits_mm=[0.2..0.5], kind=pin|slot|hinge) -> fits (fit_mm gap_mm x_mm) samples   models.out
print.relieve_first_layer(model, depth_mm=0.4, inset_mm=depth, printer) -> relieved_area_mm2 layers volume_mm3
print.zones(model, source=intents|tags|auto, tags=[], grow_mm=0.15, reach_mm=4, printer)
    -> zones (name role direction_deg volume_mm3)                     models.zone_<name>
print.orient(model, printer, candidates=auto|faces, top_k=3)
    -> rows (rotation_deg overhang_mm2 support_est_mm3 height_mm bed_contact_mm2 islands)
print.place(model, printer, rotate_deg=0, at_mm=bed centre) -> fits_bed plate_transform bbox_min_mm bbox_max_mm
print.arrange(models, printer, gap_mm=5, rotate=true) -> plates placed (model plate x_mm y_mm rotation_deg)
    utilisation_ratio                                                 models.plate<k> (assemblies)
gen.vessel(mid_radius_mm, height_mm, wall_mm, floor_mm, twist_deg=0, lip=round|flat, layer_mm=0.2)
    -> wall_width_min_mm wall_width_max_mm capacity_ml volume_mm3
gen.bracket(kind=L|T|corner, thickness_mm=3, leg_a_mm=30, leg_b_mm=40, width_mm=20, holes=M4, fillet_mm=2)
    -> volume_mm3 holes                                               [brep, beta]
gen.enclosure(inner_mm, wall_mm=2, lid=screw|snap|slide, fastener=M3, corner_r_mm=2, clearance_mm=0.2)
    -> outer_mm volume_mm3 lid_gap_mm   models.base lid out (assembly) [brep, beta]
```

Planned (reserved contracts): `print.split_for_bed`, `print.support_blocker`, `gen.knob`, `gen.cable_clip`,
`gen.grid_bin`, `gen.hinge_box`.

```
cadforai print.pip_hinge 'origin_mm=[0,0,4]' 'knuckles=[{"length_mm":8,"part":"a"},{"length_mm":8,"part":"b"},{"length_mm":8,"part":"a"}]' feature=hinge1   # bash
@'
{"origin_mm": [0, 0, 4], "knuckles": [{"length_mm": 8, "part": "a"}, {"length_mm": 8, "part": "b"},
 {"length_mm": 8, "part": "a"}], "feature": "hinge1"}
'@ | cadforai print.pip_hinge --json -                                                       # PowerShell
cadforai check.intent model=hinge1                 # its intents
cadforai print.zones model=plate source=auto       # zones for sparse necks
```

## How it works

- **Joints.** Part p = (body - cut_p) + add_p; fits default to the printer's `fit.pip_*_mm`. `models.out` (add_a +
  add_b) carries `<feature>_clearance`, `_z_gap_layers`, `_stop`, `_solid_zone`; `data.joint` feeds `asm.create`.
- **Hinge.** Horizontal axis, axis height >= `knuckle_r_mm`; a knuckle without `start_mm` follows the previous one.
  45 deg pyramid pins in pockets `fit_radial` off their facets, `fit_bridge` over them: no face over air is flatter
  than 45 deg. A pin must reach max(2.5 nozzles, `fit_radial`) into its b knuckle (else a retry closes the gaps).
  A stop lands the knuckle on part a's body, on the +w = z x axis side for stop > 0.
- **Swivel.** A headed pin (neck r 2.5 mm x `scale`) in a ring with a 45 deg roof, a tongue through a slot; sizes
  follow from the neck, fits, nozzle and layer; too small a scale is refused with the least one.
- **Zones.** Each face group's hull grown `reach_mm` + `grow_mm` all round (what `gcode.coverage` measures);
  `auto` grows `check.fdm`'s `FDM_SPARSE_CORE` necks; `tags` need `source=tags`.
- **Orient.** Axis directions and the largest planar faces down, on exact layer sections: overhang (a 45 deg chamfer
  raises none), support = steep area x height over what is below, islands.
- **Place, arrange.** Footprint centre to the plate point, lowest point to z 0; `FDM_BED_FIT` carries a fix.
  Shelves of minimum-area rectangles `gap_mm` apart and `gap_mm`/2 inside the bed's edges, a new plate when full.
- **Vessel.** Rings of the wall centre `r(theta, z)` (an expression, `"30"` for a cylinder, or `[[z_mm, r_mm]]`)
  offset +-wall/2 in their plane; columns from a 0.002 mm chord tolerance; capacity exact for the mesh.
- **Generators** call `part.*` and `std.hole_spec`; steps save as `<feature>_tmp_*`. Bracket holes keep 1 mm to
  every edge. Enclosures: square corner posts, `corner_r_mm` <= wall, the lid printed face down; the intents
  `_clearance` and `_min_wall` (thinnest designed wall - 0.025) pass `check.intent`.

## Accuracy and limits

- Joint gaps are polygon-exact; clearance intents ask for the gap less the facet loss and 0.002 mm.
- Swivel cuts reach 40 neck radii from the axis; hinge stops within 90 deg (overhang warning past 45).
- Orientation resolution is one layer; support is an estimate. Brackets and enclosures need B-rep.
