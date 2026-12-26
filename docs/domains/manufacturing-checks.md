---
package: WP-check
tier: P0
---
# Manufacturing checks: 3D printing, CNC machining, injection molding

Will it print, mill or mold? `check.*` ops return checks (pass, near, warn, fail, margin) and findings clustered
within 2 mm, each at the worst spot (on or inside the region) and named by its face.

## Ops

```
check.solid(model) -> valid watertight manifold bodies open_edges nonmanifold_edges duplicate_tris degenerate_tris
    slivers self_intersections
check.fdm(model, printer=printer:fdm_generic_0.4, layer_plan="profile", overhang_deg=45, z_gap_layers=2,
    between=None, bridge_max_mm=None, island_share_ratio=0.03, place=true, overhang_file=false)
    -> layers bodies bodies_off_bed fits_bed fits_bed_rotated_deg islands overhang_mm2 thin_under_1line_mm2
       thin_under_2lines_mm2 sparse_core_area_mm2 predicted_fill_min_ratio bridge_max_span_mm z_gap_min_layers
       xy_gap_min_mm first_layer_contact_mm2 first_layer_gap_min_mm
check.sla(model, printer=printer:sla_generic_msla, required_openings=None, opening_loss_mm=0, max_peel_area_mm2=None)
    -> islands cups cup_volume_mm3 trapped_volume_mm3 drain_holes min_wall_mm peel_area_max_mm2 peel_layer
       peel_z_mm cavities min_holes_per_cavity hole_limit_mm cavity_details
check.sls(model, printer=printer:sls_generic_pa12, required_openings=None, opening_loss_mm=0, max_section_mm=None)
    -> trapped_powder_volume_mm3 escape_holes min_wall_mm min_clearance_mm thick_section_max_mm
       section_basis thick_section_at_mm cavities min_holes_per_cavity hole_limit_mm cavity_details
check.cnc(model, machine=machine:cnc_3axis_generic, setups=["-z"], tools=None, require_drill_reach=false,
    stock_allowance_mm=0, fixture_reserve_mm=[0,0,0], drill_extra_mm=0)
    -> inaccessible_area_mm2 min_inner_radius_mm tool_r_mm max_depth_width_ratio thin_wall_min_mm
       deep_holes nonstandard_drills short_drills unlisted_drills unknown_reach drill_reach usable_travel_mm
check.molding(model, pull="+z", parting="auto", min_draft_deg=1, molding=molding:generic_abs,
    wall_basis=measured, shrink_range_pct=None, cavity_size_mm=None, size_tolerance_mm=None)
    -> area_below_draft_mm2 undercut_area_mm2 wall_min_mm wall_max_mm wall_ratio sharp_internal_corners
       thick_zones cavity_size_mm finished_min_mm finished_max_mm max_size_error_mm
```

`check.solid` judges every body by itself and against the others. One that is inside out, there twice, overlaps another or
lies in its material makes the model invalid, with a finding at its place. Bodies that touch, real cavities and loose
bodies in them are fine ([the rule for bodies](io.md#files-with-several-bodies)). A file is judged as it is written, and
not as the solid that `io.read` makes of it.

| Process | Operation | Evidence |
|---|---|---|
| Five-axis mill | [check.cnc5](../ops/check.cnc5.md) | inaccessible surface, angle samples and boundary uncertainty |
| Lathe | [check.turning](../ops/check.turning.md) | spindle origin, radial variation, stock diameter, undercuts |
| Casting | [check.casting](../ops/check.casting.md) | thick regions, radius estimates, wall, draft and undercuts |
| Metal powder bed | [check.dmls](../ops/check.dmls.md) | overhang layers, unsupported downskin and trapped powder |
| Multi Jet Fusion | [check.mjf](../ops/check.mjf.md) | trapped volume, usable holes by chamber and body clearance |
| Thermoforming | [check.thermoform](../ops/check.thermoform.md) | blank fit, draw ratio, thinning estimate and negative draw |
| Weld preparation | [check.weld](../ops/check.weld.md) | largest root gap, approach and obstructions |

```
cadforai check.fdm model=part.stl
cadforai check.cnc model=bracket setups='["-z", "+x"]' tools='["tool:endmill_3"]'          # bash
@'
{"model": "bracket", "setups": ["-z", "+x"], "tools": ["tool:endmill_3"]}
'@ | cadforai check.cnc --json -                                                          # PowerShell
cadforai check.rules model=bracket pack=cnc.shop_basic          # also fdm.basic, molding.basic
```

## Map the overhangs

Set `overhang_file=true` to request `files.overhang`, a CSV of the exact projected regions
used by the layer check. The columns are `layer,z_mm,ax_mm,ay_mm,bx_mm,by_mm,cx_mm,cy_mm`.
Each row is one triangle at a model-space Z. Layers start at 1. A refined layer may have
several Z values. Use the individual triangles rather than filling the bounding rectangle of
an overhang. A header with no rows means the calculation found zero projected area.

```json
{"op":"check.fdm","params":{"model":"fixture:chamfer_block:angle_deg=40,segments=64","overhang_deg":45,"overhang_file":true}}
```

For this example the projected area is about 235 mm². For each triangle compute half the
absolute 2D cross product of B minus A and C minus A. The sum across layers reconstructs
`overhang_mm2`. Compare it with the projection of the two concentric 64-sided contours.
The reported accuracy describes the layer approximation. A true support decision also depends
on material, orientation, the machine and slicer strategy.

## Resin and powder printer capacity

Use `check.sla` or `check.sls` with a printer profile for the intended process. Confirm
`data.printer` in the response. A configured default for another process can be replaced
by the appropriate bundled profile and a warning.

Compare `size_mm` and `bed_mm` in X, Y, Z order. The check allows translation and tests
the current orientation. It leaves the model unchanged. If `fits_bed` is false, read the
largest dimension overshoot in `bed_excess_mm` and inspect the `SLA_BED_FIT` or
`SLS_BED_FIT` finding. The suggested `fits_bed_rotated_deg` is a rotation about Z,
chosen at one-degree intervals for the most remaining clearance. Zero indicates the
original orientation fits. Null means no sampled turn works. Recheck the new orientation
for drain holes, suction cups, trapped material and thin walls. Supports and allowances
for the machine still need review.

For example, the following two bodies are separated by 12 mm. A job profile requiring
15 mm fails. The generic profile's 0.5 mm limit passes the clearance check.

```json
{"op":"check.sls","params":{"model":"fixture:two_boxes:gap_mm=12","printer":"printer:sls_generic_pa12"}}
```

`min_clearance_mm` reports the smallest distance between bodies even beyond 10 mm.
For one body the value is null. Use the full-precision result for a very small margin.
A clearance finding identifies the approximate region between the bodies' bounding boxes.

### Inspect each chamber

The resin and powder checks test the opening rule separately in each detected region.
`drain_holes` and `escape_holes` are totals over the whole model. Check
`min_holes_per_cavity` before using those totals. Two separate hollow chambers with
one usable opening each have a total of two, but both still need review.

| Result | Interpretation |
| --- | --- |
| `cavities=0`, `min_holes_per_cavity=null` | No sealed void or narrow chamber was identified at this voxel size. The opening rule has no applicable measurement. |
| A trapped region | No sufficiently wide route to the exterior was found. Read the failing trapped-volume finding, even when other regions have many outlets. |
| Fewer than two usable openings on a region with an exit | Review the warning `SLA_DRAIN_COUNT`, `SLS_ESCAPE_COUNT` or `DMLS_ESCAPE_COUNT`. The point locates the region and its reference names a nearby surface. |
| An opening of about the minimum | A round hole reads up to 1.2 voxels too narrow. One of exactly the required size counts as usable, with a warning (`SLA_DRAIN_SMALL`, `SLS_ESCAPE_SMALL`, `DMLS_ESCAPE_SMALL`) that gives the width read. Compare it with the design. |
| Two or more usable openings on every region | The opening-count check passes. Inspect cups, islands, wall thickness and other findings independently. |

Use `cad_show` with `path="data.cavity_details"` for a table of region centres,
estimated volumes, trapped flags, widest escape paths, counts and estimated opening
diameters. The `sla.drain_holes` or `sls.escape_holes` check compares the **minimum**
regional count with two by default. A sealed region has no measured exit width.
Supply `required_openings` to replace the advisory count with a mandatory minimum
per region. Read `opening_target` and `cavities_below_target`. A trapped cavity
still fails independently of the count.

Use `opening_loss_mm` for the expected reduction in **diameter** measured on
a process coupon. This adds to the printer's minimum when evaluating paths
through the supplied geometry. A 5 mm minimum and 0.6 mm loss give an effective
`hole_limit_mm` of 5.6 mm. The assumed loss does not change voxel spacing.

Regions come from a voxel grid. Connected chambers can merge or split as resolution
changes. Open pockets are excluded. Compare widths to the threshold with about a voxel
of uncertainty, especially near the limit. The check does not simulate cleaning or
resin flow. For a known sealed case, run `cadforai check.sla model=fixture:hollow_sphere`.
Expect one cavity, zero qualifying openings and a failing trapped-volume check.

### Locate a limiting layer or section

For resin printing, `max_peel_area_mm2` checks the maximum sampled area.
`peel_layer` starts at 1 and reports the first maximum. `peel_z_mm` locates
that section in model coordinates. A 10 mm cube has a 100 mm² cross-section,
so a 90 mm² budget gives a −10 mm² margin. Area is a geometric proxy. Peel
force also depends on the process. `cup_volume_mm3` covers downward cups
connected to the outside and is separate from trapped volume.

For powder printing, `max_section_mm` limits the largest sampled inscribed
diameter. Use `thick_section_at_mm` to find the point to inspect. A negative
`section_margin_mm` fails. If `section_basis` is `ray_percentile` or `missing`,
the section check is incomplete. A ray percentile cannot establish a maximum.

## Machine travel in each CNC setup

`check.cnc` reads `travel_mm` from the selected machine profile. Look at
`data.setup_travel.cols` and `rows`. Each row uses the requested spindle-to-tip
direction. The part is rotated into a frame where that direction points down the
machine Z axis. For a tool pointing along positive Z the reference rotation is a
half turn about X. Otherwise it uses the shortest rotation.

- `size_mm` gives the three extents in that reference frame.
- `fits_at_zero` tests the aligned part after translation. `turn_deg` gives an additional
  turn about the machine Z axis if one is needed. The search uses one-degree steps.
- `fits` indicates whether the setup fits after an allowed turn. `fits_travel` requires
  every requested setup to fit. Without travel dimensions these fields are null.

For example, assume 16 × 12 × 10 mm of travel and a part with those same dimensions.
With `setups=["-z","+x"]` the first setup fits. In the second, the 16 mm dimension
aligns with the machine's 10 mm travel direction. No in-plane turn resolves the
6 mm excess. The result includes a `CNC_TRAVEL` finding for setup 2.

Use `stock_allowance_mm` for extra stock **per side**. The three
`fixture_reserve_mm` values describe the total reserved travel on X, Y and Z
in the machine frame. Subtract the stock twice and the reservation once from
each travel dimension to get `usable_travel_mm`. On a 500 × 400 × 400 mm
machine, 1 mm stock and [10, 20, 30] mm reserve leave 488 × 378 × 368 mm.
Turning the part keeps this reserve fixed. Without travel data a requested
allowance check is incomplete.

Check actual clamps, tool projection, holder paths and machine-specific motion restrictions separately. For a cutting
bed and stock thickness, see [2D cut inspection](fits-and-cutting.md#cutting-bed-and-stock-limits).

### Can the listed drills reach the measured holes?

The standard-size test and the inventory check answer different questions. A
standard diameter can be absent from a particular tool list. To require a listed
match, send this example to `cad_call` in a scratch project.

```json
{
  "op": "check.cnc",
  "params": {
    "model": "fixture:plate_holes",
    "tools": ["tool:endmill_3", "tool:drill_5"],
    "require_drill_reach": true
  },
  "detail": "full"
}
```

Look for four holes with 5 mm diameter and 5 mm depth. Read `data.drill_reach`
by column name. It selects the longest known flute among drills within 0.01 mm
of the measured diameter. `margin_mm` is flute length minus hole depth. The example
profile lists 52 mm of flute, leaving a 47 mm nominal difference. Supply
`drill_extra_mm` to subtract a further allowance from the margin. A 2 mm
allowance leaves 45 mm. The table retains the measured part depth.

| Row status | How to interpret it |
| --- | --- |
| `fits` | At least one matching flute is as long as the measured hole depth. This comparison alone allows zero margin. |
| `short` | Every listed match has a known, insufficient length. `short_drills` counts affected holes. This warns by default and fails when required. |
| `unlisted` | No matching drill appears in the list. This contributes to `unlisted_drills` and fails when required. |
| `unknown_length`, `unknown_depth`, `unknown_diameter` | The available information cannot decide. Check `unknown_reach`. A required check is incomplete unless a known failure takes priority. |

If feature recognition is unavailable the hole results are null, with
`W_CHECK_NO_FEATURES` and an incomplete result unless something else failed.
Review access from the intended side, available projection, tool holders, tip
allowances, through-hole clearance and alternative setups separately. The comparison
uses the measured depth from one side. It makes no claim that a machining setup is ready.

## Split a core and cavity

Use [mold.split](../ops/mold.split.md) with a solid, a pull direction and
an optional parting height. For example, send
`{"model":"fixture:box:x_mm=20,y_mm=20,z_mm=10","pull":"+z","margin_mm":5}`.
The 30 × 30 × 20 mm stock loses 4,000 mm³ to the part. The parting plane
is at Z = 5 mm. The negative half is `models.core` and the positive half
is `models.cavity`, both in the original frame. Export each separately.

Automatic selection maximizes the cross-section area perpendicular to the
pull, preferring the middle on ties. The section area is quadratic between
mesh vertex heights. Dense meshes use a bounded uniform search, reported as
`section_search="sampled"` with `W_ESTIMATE`. A specified `parting_mm` is
the signed distance along the normalized pull direction from the world origin.

Review `pieces`, `impression_mm3`, `peak_overlap_mm3` and `opening`. Both
halves are moved away from the plane in steps of `release_step_mm`. Separately
check each half for interference with the stationary part. A locked geometry
can return models and a failing verdict. For example, splitting
`fixture:sphere:r_mm=10` at 5 mm instead of its 10 mm center traps material.
Increase `release_samples` for finer steps. Contacts between samples can be
missed. Review draft and undercuts with `check.molding`. Shrinkage, vents,
gates, side actions, ejection and working clearance need separate design.

## Screen molding shrinkage

Supply a measured low and high percentage as `shrink_range_pct`. The two
percentages express loss relative to cavity length. The calculation applies
them uniformly in the finished model's XYZ axes. Supply `cavity_size_mm`
for a proposed tool or omit it to estimate cavity dimensions at the midpoint.
The `cavity_basis` field identifies the choice. No shrinkage is inferred from
a material name.

```json
{"op":"check.molding","params":{"model":"fixture:box:x_mm=99,y_mm=49.5,z_mm=1.98",
 "shrink_range_pct":[0.5,1.5],"size_tolerance_mm":0.2}}
```

For a 99 mm target the midpoint gives a 100 mm cavity. The predicted X range
is 98.5 to 99.5 mm. The 0.5 mm maximum deviation exceeds the requested
bilateral tolerance, so `MOLD_SIZE` fails. Draft is checked independently.
Missing draft area gives an incomplete check. Review flow, anisotropy,
warpage, gating and cooling with the toolmaker.

## Choose the reference wall for molding

The effective draft limit is the larger of the requested angle and the process
profile's minimum. Read `draft_limit_deg` and the selected `molding` profile ID.
For thick zones and corner radii, choose a reference that matches the question.

| Question | Parameter | Effect |
| --- | --- | --- |
| Is a zone unusually thick for this part? | `wall_basis="measured"` | Uses the median wall sample. This is the default. |
| Does the geometry meet a prescribed nominal wall? | `wall_basis="profile"` | Uses `nominal_wall_mm` from the process profile. A missing nominal gives `E_PROFILE_INVALID`. |

Use the following MCP call to inspect the bundled ABS profile's nominal wall.

```json
{
  "op": "check.molding",
  "params": {
    "model": "fixture:cube:size_mm=4",
    "molding": "molding:generic_abs",
    "wall_basis": "profile"
  }
}
```

In this example the wall samples give a 4 mm median. The profile uses a 2.5 mm
nominal, a thick-zone threshold of 5 mm and a minimum corner radius of 1.25 mm.
Read `median_wall_mm`, `nominal_wall_mm`, `thick_limit_mm` and `corner_limit_mm`
separately. A zero corner-radius ratio disables that rule. A measured run with
no median reports `wall_basis="minimum"` and warns about the fallback. The profile basis
requires a nominal wall inside the profile's stated wall limits. Inconsistent limits
give `E_PROFILE_INVALID`.
The profile's absolute wall and draft checks still apply. The cube has vertical
walls, so it can fail draft regardless of the thick-zone result.

## Compare milling and turning access

Run `check.cnc5` on `fixture:t_slot` with
`machine="machine:cnc_5axis_generic"`. Compare `tilt_max_deg=0` with 90.
The vertical setup leaves hidden surfaces. At 90° a side direction provides
access. The `setups` table lists directions that add visibility, starting
with the vertical approach. Decrease `step_deg` to sample more directions.
The method excludes already exposed stock planes. It traces sight lines
to surface samples and reports an area near visibility boundaries.
`tool_d_min_mm` identifies the smallest milling tool on the machine.
Check actual tool radius, holder, fixture, travel and collisions separately.

On `fixture:stepped_shaft`, `check.turning` with `axis="+z"` reports
20 mm stock diameter. Check `axis_origin_mm` for translated parts.
The profile lists maximum and minimum radii of each cross-section ring.
`tol_mm` includes the difference between polygon chords and the true circle.
Only one section per axial interval is sampled, with up to 256 intervals.
A turned shape may still require an internal boring tool. Review the
separate radial access finding and compare with another axis or mesh size.

## Find casting hot spots

Pass `fixture:cube_on_plate` and `min_wall_mm=3` to `check.casting`.
The 5 mm wall clears the minimum. The cube produces one local thickness
peak and the vertical walls need draft. The cutoff radius defaults to
1.5 times the wall minimum. Change `hot_spot_factor` to select another
cutoff. The `peaks` table lists connected maxima of the voxel distance
to air, with radius and XYZ coordinates in millimetres. Inspect
`voxel_mm` before using the locations. Use `min_draft_deg` and `pull`
for a separate check with `measure.draft`. These geometric indicators
do not predict solidification time or feeding.

Draft counts by its size, whichever way a wall leans. A wall that leans the wrong way
is an undercut, like a groove between two flanges or a cross hole: surface that is hidden
from both sides of the pull. `undercut_area_mm2` gives its area as `check.molding` measures
it, and `CASTING_UNDERCUT` its place. It is a warning, because a core or a loose piece can
form it. Try another `pull` first.

## Inspect metal and polymer powder builds

The supplied profiles are illustrative. Replace their limits with the
qualified values for the actual machine, material, orientation and process.

- Use `check.dmls` and `printer="printer:dmls_generic"`. The profile's
  45° overhang threshold is measured from the vertical. It is a screening
  assumption based on the [metal design guide](https://www.protolabs.com/resources/design-tips/how-to-design-and-manufacture-metal-3d-printed-parts/).
  The nominal envelope follows the [EOS M 290 dimensions](https://www.eos.info/metal-solutions/metal-printers/eos-m-290).
  Deduct build plate and fixture allowances when setting usable height.
  Layer offsets measure projected overhang. Downskin uses the actual sloping
  triangle areas beyond the limit. A separate `supports` mesh in the same
  coordinate frame enables sampled vertical gap checks against
  `support_gap_mm`. A 10 × 20 mm horizontal projection still reports
  200 mm² overhang after support is added, while its unsupported area can
  fall to zero. Verify support anchoring and thermal behavior separately.
  Powder in a void without an opening of the profile's `min_escape_hole_mm`
  fails with `DMLS_TRAPPED`. The chamber table and the count of openings
  work as in the other powder checks.
- Use `check.mjf` and `printer="printer:mjf_generic_pa12"`. The profile
  shares the generic PA12 screening limits with SLS. A supplied SLS
  profile is explicitly identified as a proxy. Use `required_openings`
  and `opening_loss_mm` to test powder removal assumptions. A minimum
  hole count applies to every chamber. Check the estimated trapped volume
  and the chamber table even when the total outlet count is high.
  See [HP's design guidance](https://www.hp.com/us-en/printers/3d-printers/learning-center/how-to-design-3d-print-model.html).

## Screen a thermoforming tool

Place the mold with its planar base at minimum Z. For a 100 × 100 × 50 mm
box and `sheet_mm=[100,100]`, the exposed area is 30,000 mm² and
`draw_ratio` is 3. Uniform volume conservation gives a thickness fraction
of one third. The local estimate apportions material by a conformal surface
map with a free perimeter. It can predict thinner regions. Read
`min_thickness_ratio`, `thinnest_at_mm` and `undercut_mm2`. A map that
cannot be resolved leaves local thinning unknown. Review clamping,
temperature, friction and measured thinning before making tooling.

## Check a weld root and torch access

Pass this object to `check.weld`.

```json
{
  "model": "fixture:t_joint",
  "welds": [{"a":"base.top","b":"web.bottom","type":"fillet","side":"both"}],
  "max_gap_mm": 1, "torch_d_mm": 6, "stand_off_mm": 10
}
```

The 1.5 mm gap fails the 1 mm limit even though both approaches are clear.
Pick opposing planar contact faces, with normals within 30° of opposite.
The check uses the two longest parallel edges of their projected overlap.
Use `side="either"` if either edge suffices, `"both"` for both edges or
`"first"` and `"last"` in the local face frame. Inspect each seam's gap,
sample count, location and direction. The screening approach is 45° for
fillet and lap welds and lateral for butt welds. Rays sample the cone up to
the nozzle and a cylinder beyond it. Narrow obstructions between samples
can be missed. Confirm the full torch envelope, accessibility and weld
procedure. For load calculations use [calc.weld](../ops/calc.weld.md).

## Reading results

When a required wall measurement is unavailable in the resin, powder, milling or
molding checks, the result stays incomplete unless another rule fails. Check the
input mesh and resolution before interpreting a missing wall thickness.

- Ids `fdm.*`, `cnc.*`, `mold.*` ...; codes `FDM_*`, `CNC_*`, `MOLD_*` ...: `size` in the code's unit, `value`
  and `limit` in `unit`. `fix`: FDM_Z_GAP a gap_mm, FDM_SPARSE_CORE a `solid_zone` intent, FDM_BED_FIT a turn.
- CNC setups are tool directions, spindle to tip (`-z` cuts faces facing +z; or `"0,0,-1"`).
- Profile limits are floors: molding min_draft_deg, machine min_inner_radius_mm.
- Profiles: `machine:cnc_3axis_generic|cnc_5axis_generic|cnc_router_generic`, `tool:endmill_1..12`,
  `tool:ballmill_3|6`, `tool:drill_2.5..10.2`, `molding:generic_abs|generic_pp`.

## Algorithms

- FDM: exact mid-layer sections. Overhang = a layer's area beyond the layer below offset by dz tan(overhang_deg)
  (a tessellated 45 deg chamfer reads 0). Thin: openings by half a line and a line. Necks (narrower than both
  sides within 4 mm) eroded by w = outer + (walls - 1) inner predict fill (A - core + density x core) / A; under
  0.9: FDM_SPARSE_CORE. Gaps between every pair of bodies (`between` narrows them); xy against
  `fit.pip_radial_mm`. A body no mid-plane cuts: FDM_NO_LAYER.
- SLA, SLS (voxels): trapped = sealed voids plus cavities whose every way out is narrower than the minimum hole.
- Walls: thinnest exact on the mesh (rays between nearly opposite faces); thick sections from inscribed spheres.
- CNC: inaccessible = surface no setup reaches, stock faces excepted (T-slot from -z: ceiling, floor under the
  lips, walls; never grows with setups). On exact depth slices a tool of radius r leaves (r^2 - rc^2)(1 - pi/4)
  per corner of radius rc; min_inner_radius_mm is the largest r leaving nothing (round holes are drilled).
  Pockets: depth / (2 x inscribed radius). Holes (`measure.features`): deep over 10 x d; DIN 338 sizes.
- Molding: draft from `measure.draft`; undercut = surface neither half releases (a numeric parting splits
  them); thick zones over max_thick_ratio x the chosen wall reference; sharp corners: concave creases over 30 deg, fillets
  under min_corner_r_ratio x that wall.

## Accuracy

- A wall, a gap or a span meets its limit when it misses it by no more than 0.001 mm, in every check on this page. A gap
  of 0.349 mm passes a limit of 0.35, one of 0.345 mm fails. What is measured less exactly is near the limit up to its
  accuracy, on both sides: a bridge up to 0.05 mm, the wall of a tube up to about 0.01 mm.
- check.fdm: abs_mm 1e-3, abs_mm2 0.01, ratios 0.005; `overhang_mm2` bounds curved surfaces' cut-off ring.
- Layers: slicers cut every layer in its middle. What ends less than half a layer above the last full one is not
  printed, and the layer checks leave it out as well. A sheet thinner than half the first layer has no layer:
  `FDM_NO_LAYER`. Where a layer just cuts the tip of a round top, the tip is no thin wall. It has to be wide enough a
  quarter of a layer lower and gone a quarter higher.
- Thinnest walls exact; thick side voxel / 2; hole widths +- one voxel; trapped volumes and areas (exact for whole
  faces) within their `accuracy` entry; min_inner_radius_mm +- 0.5 %.

## Limits

- check.cnc: no tilted setups, tool length or holders (5-axis profiles warn); no measure.features: hole metrics
  null (W_CHECK_NO_FEATURES). check.molding: no flow or cooling; fillets on labelled meshes and B-reps.
- Cores printed solid by slicers: printer key `infill.solid_below_mm2` (off).
- A configured default printer of another process is replaced by the op's own (W_CHECK_DEFAULT_PRINTER).
