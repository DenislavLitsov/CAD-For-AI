---
package: WP-gcode
tier: P1
---
# G-code analysis: the as-printed twin

Is the print what the model says? `gcode.*` ops read FDM G-code into a toolpath (moves as columns) and measure
the beads against the model: fill per layer, solid zones, line direction, gaps between parts, seams, bridges,
slice-to-slice changes and voxels for FE.

## Ops

```
gcode.read(path=None, flavor=auto|marlin|klipper|reprap, plate_transform=None, content=None)
    -> layers moves extruded_mm3 time_s slicer slicer_version bounds_min_mm bounds_max_mm     models.out (toolpath)
gcode.stats(toolpath) -> time_s travel_m retractions z_hops layers features
gcode.fill(toolpath, model, min_ratio=0.95) -> layers_compared layers_in_minimum min_ratio low_layers
    layers_total layers_excluded missing_layers layer_reasons                                 files.per_layer
gcode.coverage(toolpath, model, zones="intents", load_dir=None, along_deg=30, reach_mm=None) -> fill_min_ratio along_min_ratio zones
gcode.gaps(toolpath, model, min_gap_mm=0.25) -> min_bead_gap_mm at_layer pairs (a b min_gap_mm layer empty_layers)
    fused_pairs touching_pairs
gcode.seams(toolpath, model, near_mm=0.8) -> seams seams_on_tagged_faces
gcode.bridges(toolpath, model=None) -> unsupported_beads max_unsupported_mm
gcode.register(toolpath, model) -> offset_mm rotation_deg residual_mm transform reference
gcode.compare(a, b, model=None, max_time_delta_pct=3, max_travel_delta_m=5, max_solid_fill_short_layers=0)
    -> time_a_s time_b_s time_delta_pct travel_delta_m filament_delta_g retractions_delta layers_a layers_b
       layers_compared layers_judged layers_missing layers_added settings_changed solid_fill_short_layers
       seams_moved features                                                                   files.per_layer
gcode.twin(toolpath, model, zones="intents") -> registration_mm wall_residual_mm extruded_vs_model_min_ratio zones
    min_bead_gap_mm seams_on_tagged_faces
gcode.voxelize(toolpath, voxel_mm=0.1, region=None) -> filled_ratio voxels                      files.voxels
gcode.thermal_history(toolpath, voxel_mm=0.5) -> layer_time_min_s layer_time_max_s reheat_count files.thermal
```

## Estimate layer times and reheating

Pass `models.toolpath` from a local slice or `models.out` from `gcode.read` to
[gcode.thermal_history](../ops/gcode.thermal_history.md). This example runs without a slicer.

```sh
cadforai gcode.thermal_history 'toolpath=fixture:gcode_square_loop:side_mm=20,feed_mm_s=20' voxel_mm=0.2 cooling_s=2
```

An 80 mm loop at 20 mm/s takes four seconds. The layer duration includes its travel moves.
Inspect `layers` for start time, duration, occupied cells receiving material and first reheats.
The times follow commanded feeds. They exclude acceleration, pauses and temperature waits.

The model deposits each layer at the midpoint of its printing moves. It uses the bead
occupancy from `gcode.voxelize`, mixes incoming material into partly occupied cells and
solves vertical heat conduction between printed neighbours. Air cooling is exponential.
`reheat_count` counts distinct cells that cool below `glass_degc` and later return to
that temperature or above before printing ends. The NPZ in `files.thermal` contains grid indices,
origin, spacing, printed fractions, final temperatures and first cooling and reheating times.
NaN denotes a crossing that was never observed.

The defaults are illustrative. Set `nozzle_degc` (210), `glass_degc` (60), `ambient_degc` (25),
`cooling_s` (8) and `diffusion_s` (10 seconds across 1 mm) for the case being studied.
These are explicit inputs even if the file records other machine settings. Recheck at another
resolution and compare fractions as the voxel count changes. This screening model omits
bed heating, fan schedules and lateral conduction. It cannot certify bond strength or predict
measured temperatures without calibration.

## Read and compare a print

When checking reinforcement, `gcode.coverage` uses each solid-zone intent's
`reach_mm`. The same distance is passed by `check.intent`. For a bare face
selector the default is 4 mm. Pass an explicit `reach_mm` to investigate a different
neighbourhood. Compare `fill_min_ratio` and `along_min_ratio` separately. A filled
cross-section can still have little extrusion aligned with the load.

`gcode.read path=plate.gcode` saves `plate-toolpath`; a `.gcode` path also works wherever a toolpath does.
`slice.run` returns `models.toolpath` and runs `gcode.fill` and `gcode.compare` itself.

```
cadforai gcode.read path=plate.gcode
cadforai gcode.twin toolpath=plate-toolpath model=part
cadforai gcode.coverage toolpath=plate-toolpath model=part zones='["neck_zone"]' load_dir=+y
```

PowerShell keeps list values intact as JSON through `--json -`:

```
@'
{"toolpath": "plate-toolpath", "model": "part", "zones": ["neck_zone"], "load_dir": "+y"}
'@ | cadforai gcode.coverage --json -
```

## Verify the fill denominator

Read the following fields together in `gcode.fill`. The two groups in `layer_reasons`
are mutually exclusive. Each row has `group`, `reason` and `layers` columns.

| Field | What the number counts |
| --- | --- |
| `layers_total` | All layer positions considered, including missing model layers |
| `layers_excluded` | Rows outside comparison, including sparse infill, bridges and unlabelled toolpaths |
| `layers_compared` | Total minus excluded, including geometry exceptions |
| `layers_in_minimum` | Compared layers after removing geometry exceptions |
| `missing_layers` | Expected sections with no deposition. Their fill ratio is zero and they contribute to the minimum. |

For example, the built-in solid `fixture:gcode_box` with a 20 × 20 × 2 mm reference box
has ten compared layers. The first is an exception, leaving nine for `min_ratio`.
With `fixture:gcode_box:infill=sparse` all ten layers are excluded. Both `gcode.fill`
and `gcode.twin` return `incomplete` when a minimum cannot be measured, unless a failure
elsewhere makes the verdict `fail`.

The CSV's `judged` and `reason` columns identify each decision.

- `judged=0` means excluded. Reasons include `sparse_infill`, `bridge`,
  `sparse_infill+bridge`, `no_feature_labels` and `no_model_section`. A combined reason
  counts once. A bridge anywhere on a plate can exclude the corresponding layer, and so can walls
  over air, which slicers lay as thick as bridges.
- `judged=1` with `first_layer`, `shell`, `narrow` or `face` is a geometry exception. A low
  ratio can appear in the table for review without setting the minimum. With `face` the model
  has a face in the middle of the layer, which a slicer may print there or not. The ratio
  belongs to the section on the side that the layer follows.
- `judged=1` with an empty reason contributes to the minimum. An index of `-1` identifies
  a missing layer. Use `z_mm` to locate it between adjacent printed layers.

## Reading results

- Columns: layer, x0..z1_mm, feature, run (one continuous path), object, feed_mm_s, kind (0 travel, 1 extrude,
  2 retract, 3 wipe), e_mm3 (after M221), width_mm (from volume), height_mm, slicer_width_mm.
- Bounds are bead edges (centre lines +- w/2, z from the first layer's bottom).
- Twin ops register first; walls over 0.05 mm off raise E_TWIN_REGISTRATION. Offsets are against the recorded
  plate transform (or the model passed as placed); round outlines leave the turn unknown (abs_deg 180); without
  a placement `gcode.twin` gives registration_mm null.
- Fill and coverage use the model's layers, counted from the bed or the raft: a layer the toolpath never prints counts
  0, so truncated prints and lost first layers fail. The bed lies at the printer's `z_offset` when the file names it.
- Parts beside each other: `min_gap_mm` between their beads. Parts above each other need a layer without plastic
  between them (`empty_layers`). With none, beads that lie on each other are fused and the gap reads 0. A gap in height
  under one layer can vanish in the slice. A slanted gap from one layer to the next is measured inside the layers only.
- Bodies that touch or overlap in the model itself have no gap: GCODE_BODIES_TOUCH warns that they print as one part.
  `touching_pairs` counts them, `fused_pairs` does not. Mesh files often draw one part as several shells. Unite them
  with `mesh.bodies action=split` and `mesh.boolean op=union`. Parts that should move need a gap in the model: for a
  print-in-place joint both numbers must be 0.
- Seams count on the wall faces whose outline passes within near_mm in the layer plane (top and bottom faces
  carry none); seams_on_tagged_faces counts the faces of no_seam intents.
- Compare maps each slice back by its recorded plate transform: a print placed elsewhere is unchanged. Layers pair by
  height. `layers_missing` counts those `a` prints and `b` does not, or prints without an outer wall, and fails. Pass
  `model` (of `b`) when the part was made lower on purpose. Plastic is compared on `layers_judged` layers, whose
  outline did not change, nor that of the layers above and below that decide where solid fill goes. A hole that got 0.02
  mm wider is a changed outline. When this is not every layer of `b`, the verdict is `warn` at best: a taller part, a
  little more clearance or a new layer height is a change to look at, not lost infill.
- `solid_fill_short_layers` counts the layers where `b` lacks walls, solid lines, bridges or infill, and the finding
  says which. Two slices of one model at the same place on the plate may differ by half a percent. Where the part
  changed on other layers, its infill may differ by a tenth.
- Compare slices at the same place on the plate. When the part was moved, turned or got another size, its infill lies
  elsewhere on it. Then the walls may lack 2 %, and the rest as much as one line along the outline holds, which can be
  all the infill of a small part. At another layer height only solid lines are compared, per mm.
- `settings_changed` names the settings of walls and infill that differ between the files. Then less plastic may be
  what you asked for: the infill is not compared, less of the other lines only warns, and the verdict is `warn` at
  best. It is null when neither file names such settings, as with some other slicers. Then less plastic fails, whether it
  was lost or asked for.
- A finding marks the worst spot of its place; `size` is how far that lies beyond the limit, `z_mm` spans the place.
- Codes: GCODE_LOW_FILL, GCODE_HIGH_FILL, GCODE_ZONE_FILL, GCODE_ZONE_ACROSS, GCODE_BARE_SPOT, GCODE_FUSED,
  GCODE_GAP_NARROW, GCODE_BODIES_TOUCH, GCODE_SEAM_ON_FACE, GCODE_SEAM_MOVED, GCODE_SOLID_FILL_SHORT,
  GCODE_LAYER_MISSING, GCODE_UNSUPPORTED. Warnings: W_GCODE_NO_FEATURES (no ;TYPE: comments), W_GCODE_NO_WALLS (walls
  unchecked), W_GCODE_PLATE_FRAME.

## Algorithms

- Parser: one pass; G0-G3 (arcs within 0.01 mm), G20/G21, G90/G91 with M82/M83 by flavor, G92, G10/G11, M200,
  M221; feature, layer, height, width and object comments of common slicers.
- Width from volume: a stadium w x h holds A = h (w - h (1 - pi/4)), so w = A/h + h (1 - pi/4).
- Registration: plate transform, identity or bounding boxes, FFT cross-correlation of the first layer, then
  point-to-line ICP of outer walls onto the outline inset by w/2.
- Fill: extruded volume / (exact section x layer height), judged without sparse infill or bridges; reasons
  first_layer, shell, narrow, face. Coverage: bead capsules on 0.02 mm cells (coarser on big zones); along = bead
  length within along_deg of the load; bare spot = widest empty circle.
- Gaps: segment distances minus half the two volume widths; from layer to layer, beads of two parts that overlap seen
  from above. Bridges: points carried by a bead of the layer
  below (by height) overlapping a quarter width; stretches >= 1 mm. Voxels: occupied where the beads cover at
  least half of the voxel's height.

## Accuracy and limits

- Volumes and widths exact to the file's digits; registration 0.005 mm with walls; coverage within one cell
  along the zone outline (fill, along) and two cells (bare spots); bridges 0.1 mm.
- Time is the slicer's estimate when the file has one, else feed-rate time (no acceleration).
- Binary G-code (.bgcode) and tilted placements are unsupported here.
  For milling and drilling use the separate [CNC reader](cnc-toolpaths.md#nc-file-subset).
