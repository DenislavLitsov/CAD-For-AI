---
package: WP-slice
tier: P1
---
# Slicing: OrcaSlicer and PrusaSlicer from the command line, guarded and compared

Slice with a real slicer and get numbers back: layers, time, filament, the toolpath for the as-printed twin and a
comparison with the last slice. The slicer runs from an argument list in private work and data folders: your
slicer settings are never touched.

## Ops

```
slice.detect(slicer=auto) -> slicers (table name path version capabilities)
slice.config(slicer=orca, printer=printer:fdm_generic_0.4, material=material:pla, process=None, overrides={})
    -> keys config_hash effective_flow_ratio plate_offset_mm sources (table key value source) changed_from_vendor
slice.run(model, slicer=orca, printer=..., material=..., process=None, overrides={}, zones="none", rotate_deg=0,
    at_mm=None, runs=1, slicer_timeout_s=900, compare_to="last")
    -> time_s filament_g filament_mm3 layers objects placement_offset_mm rotation_deg effective_flow_ratio
       deterministic config_hash slicer_version fill_guard_low_layers compared_to
       models.toolpath; files.gcode files.project_3mf files.log; gcode.* checks of the comparison    [beta]
```

```
cadforai slice.config process=slicer:orca_fine overrides='{"wall_loops": 3}'     # bash
@'
{"process": "slicer:orca_fine", "overrides": {"wall_loops": 3}}
'@ | cadforai slice.config --json -                                              # PowerShell
cadforai slice.run model=bracket zones=intents runs=2
cadforai show r:ID data.sources                                # all rows
```

Presets: `slicer:orca_base` (vendor root: no skirt or brim), `orca_fine` (0.12 mm layers), `orca_strong` (4 walls),
`prusa_base`. Add `cadforai_profiles/slicer/<id>.json`: `{"slicer": "orca", "inherits": "orca_base", "settings":
{"process": {...}}}` (sections machine, process, filament; PrusaSlicer: printer, print, filament). Percent keys take
text (`"40%"`). Printer and material must be FDM (`process` fdm, `fdm.nozzle_degc`).

## How it works

- **Effective config.** Layers, later winning: the vendor preset (root of the `inherits` chain), the printer profile
  (bed size, nozzle, layers, widths, walls, shells, infill; a vendor bed origin is kept), the material, each preset
  above the root with only the keys it changes, `overrides`, the adapter's (no thumbnails). A value's source is the
  layer that last changed it. Flow = filament x process x the last M221 of the start G-code; `plate_offset_mm` =
  lowest corner of the printable area.
- **Placement.** One model: turned by `rotate_deg`, its turned footprint centred on `at_mm` (default: plate centre);
  several: `print.arrange`, one plate; `--orient 0 --arrange 0`. Off the plate: `E_PARAM_RANGE` with a retry.
- **Project 3MF.** Placed meshes, zones as modifier parts (solid: 100 % infill along the load), the version tag and
  the whole configuration.
- **Guards.** Success is judged from files; exit codes from `data/quirks/orca-2.4.json`; a failed run's inputs are
  kept in a zip the message names. Settings the G-code reports missing or changed warn. Fill: `gcode.fill` gives
  each judged layer's volume over section area x height; beads lose width along the outline (0.957 on a 5.6 mm
  neck), so the prediction is section minus that loss (the slice's median, a quarter to half a line width) x flow.
  A layer over 2 % below raises `E_SLICE_FILL_GUARD` unless it is the first, within the shell count of a > 5 % area
  change, or narrower than 2 line widths (`fill_guard_low_layers`). A toolpath over 1 mm outside the placed model
  is `E_TOOL_SUSPECT`; `placement_offset_mm` compares walls with the sections inset by half a line.
- **Comparison.** The index `slices` keeps the last slice per model, printer, material and slicer; `gcode.compare`
  runs against it, its checks join the verdict and the summary ends "vs last: travel +50.2 m, 14 seams moved".
  `compare_to="none"` skips it; a result id (checked before slicing) picks another slice.

## Known slicer quirks (data, each with a regression case)

| Quirk | Guard | Case |
|---|---|---|
| gui_silent: `--help` prints nothing | version from a probe slice | R-slice-0001 |
| 3mf_version_tag: exit -24 without the tag (no project settings: crash) | slice.run writes both | R-slice-0002 |
| narrow_solid_dropout: narrow solid infill dropped | fill guard, comparison | R-slice-0003 |
| vendor_plate_offset: hidden X offset | plate_offset_mm, placement_offset_mm | R-slice-0004 |
| flow_stacking: multipliers multiply | effective_flow_ratio | R-slice-0005 |
| auto_rotate: parts turned by 90 deg | `--orient 0`, bounds check | R-slice-0006 |
| no_thumbnails_headless: no OpenGL | thumbnails empty, no 3MF export | R-slice-0007 |

## Setup and limits

- Lookup: `tools.<slicer>.exe` in `cadforai.json` (`auto`: PATH, then install folders); `tools.<slicer>.args`
  precede the slicer's own (a flatpak wrapper).
- Tested with OrcaSlicer 2.4.2. PrusaSlicer is basic (`prusa-slicer-console`), untested live. Cura and Bambu Studio
  are not built in; a plugin can add one with `register_slicer`.
- Time is the slicer's estimate, filament and layers the toolpath's; `placement_offset_mm` +- 0.1 mm. Never
  cached. `slicer_timeout_s` limits each run. One plate per call.
