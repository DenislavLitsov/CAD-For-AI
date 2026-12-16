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
check.sla(model, printer=printer:sla_generic_msla) -> islands cups trapped_volume_mm3 drain_holes min_wall_mm
    peel_area_max_mm2 cavities min_holes_per_cavity hole_limit_mm cavity_details                            [beta]
check.sls(model, printer=printer:sls_generic_pa12) -> trapped_powder_volume_mm3 escape_holes min_wall_mm
    min_clearance_mm thick_section_max_mm cavities min_holes_per_cavity hole_limit_mm cavity_details       [beta]
check.cnc(model, machine=machine:cnc_3axis_generic, setups=["-z"], tools=None, require_drill_reach=false)
    -> inaccessible_area_mm2 min_inner_radius_mm tool_r_mm max_depth_width_ratio thin_wall_min_mm
       deep_holes nonstandard_drills short_drills unlisted_drills unknown_reach drill_reach              [beta]
check.molding(model, pull="+z", parting="auto", min_draft_deg=1, molding=molding:generic_abs)
    -> area_below_draft_mm2 undercut_area_mm2 wall_min_mm wall_max_mm wall_ratio sharp_internal_corners
       thick_zones                                                                                         [beta]
```

Reserved (planned; E_NOT_IMPLEMENTED until a plugin implements them): `check.dmls check.casting check.turning
check.cnc5 check.mjf check.weld check.thermoform`.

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
| Fewer than two usable openings on a region with an exit | Review the warning `SLA_DRAIN_COUNT` or `SLS_ESCAPE_COUNT`. The point locates the region and its reference names a nearby surface. |
| Two or more usable openings on every region | The opening-count check passes. Inspect cups, islands, wall thickness and other findings independently. |

Use `cad_show` with `path="data.cavity_details"` for a table of region centres,
estimated volumes, trapped flags, widest escape paths, counts and estimated opening
diameters. The `sla.drain_holes` or `sls.escape_holes` check compares the **minimum**
regional count with two. A sealed region has no measured exit width. The opening threshold
is `hole_limit_mm` from the selected profile.

Regions come from a voxel grid. Connected chambers can merge or split as resolution
changes. Open pockets are excluded. Compare widths to the threshold with about a voxel
of uncertainty, especially near the limit. The check does not simulate cleaning or
resin flow. For a known sealed case, run `cadforai check.sla model=fixture:hollow_sphere`.
Expect one cavity, zero qualifying openings and a failing trapped-volume check.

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

These are geometric checks on the part. Allow separately for raw stock, fixturing,
tool projection, holder clearance and machine-specific motion restrictions. For a cutting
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
profile lists 52 mm of flute, leaving a 47 mm nominal difference.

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

- check.fdm: abs_mm 1e-3, abs_mm2 0.01, ratios 0.005; `overhang_mm2` bounds curved surfaces' cut-off ring.
- Thinnest walls exact; thick side voxel / 2; hole widths +- one voxel; trapped volumes and areas (exact for whole
  faces) within their `accuracy` entry; min_inner_radius_mm +- 0.5 %.

## Limits

- check.cnc: no tilted setups, tool length or holders (5-axis profiles warn); no measure.features: hole metrics
  null (W_CHECK_NO_FEATURES). check.molding: no flow or cooling; fillets on labelled meshes and B-reps.
- Cores printed solid by slicers: printer key `infill.solid_below_mm2` (off).
- A configured default printer of another process is replaced by the op's own (W_CHECK_DEFAULT_PRINTER).
