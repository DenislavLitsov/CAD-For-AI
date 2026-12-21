# Fits, tolerance stacks, sheet metal and laser cutting

Use `fit.iso286` to size a mating pair, `fit.check` to inspect two diameters and `fit.stackup` to combine dimensions.
Use `check.sheet` before flattening and `check.laser` on the resulting blank. All lengths default to millimeters.

## Choose a fit and inspect the CAD model

```sh
cadforai fit.suggest nominal_mm=25 purpose=sliding
cadforai fit.iso286 nominal_mm=25 hole=H7 shaft=g6
cadforai fit.check nominal_mm=10 hole=fixture:tube:id_mm=10::tube.inner shaft=fixture:cylinder:r_mm=4.996::cylinder.wall fit=H7/g6
```

The first command returns candidate designations in `data.rows.rows`. Use the names in `data.rows.cols`.
The second reports a **25.000–25.021 mm hole**, a **24.980–24.993 mm shaft** and a diametral gap of
**0.007–0.041 mm**. A negative signed clearance means interference. A range crossing zero means either
outcome is possible. The third command checks a separate 10 mm example with a measured gap of 0.008 mm.

| Request | Inputs or output |
| --- | --- |
| Candidate fits | `purpose` is `running`, `sliding`, `locational_clearance`, `locational_transition`, `press` or `shrink`. Inspect the actual interval at your size. |
| ISO size limits | Use uppercase holes and lowercase shafts. Supply a positive basic diameter through 500 mm. A size exactly on a band boundary belongs to the lower band. |
| Precision | `hole_dev_um` and `shaft_dev_um` give [lower, upper] deviations in micrometers. Use those pairs when the displayed millimeter values round away a fraction of a micrometer. |
| Measured fit | Supply two cylindrical faces or two sets of diameter readings. Check both `hole_ok` and `shaft_ok`. A positive gap alone does not establish a fit. |
| Missing drawing size | `fit.check` rounds the hole to the nearest positive whole millimeter and reports `W_ESTIMATE`. Pass `nominal_mm` from the drawing to avoid that assumption. |

### Fitted diameter, facet range and variation

Use the drawing's basic size in `nominal_mm`. Select a single named inside cylinder for
`hole` and an outside cylinder for `shaft`. Retain the exact source references and confirm
the scale when importing STL. For a close fit, check the original B-rep and the exported
mesh separately.

- The default `basis="fit"` checks the fitted cylinder diameters. For both geometry modes,
  `clearance_mm` is the fitted hole diameter minus the fitted shaft diameter.
- For `basis="measured"` omit the faces and supply `nominal_mm`, `hole_readings_mm` and
  `shaft_readings_mm`. The two representative diameters are the midpoints of the measured
  ranges. The checks use all extrema. Include measurement uncertainty in the variation
  half-widths. These readings cover only the measured locations. Check alignment and
  roundness separately.
- With `basis="surface"`, each check uses twice the minimum and maximum radial distances from
  the fitted axis to the selected wall. For a mesh this includes points **between vertices**.
  For a cylindrical B-rep the two extrema coincide. The operation tests the selected walls only.
- `hole_variation_mm` and `shaft_variation_mm` are optional independent half-widths on
  **diameter**. A value of `"3 um"` expands the checked interval by 0.003 mm in each direction.
  They are user inputs, separate from the fitted-vertex residual reported in `accuracy`.
- `hole_ok` and `shaft_ok` require the entire checked range to fall inside each permitted
  interval. Compare `hole_range_mm` and `shaft_range_mm` with `hole_limits_mm` and
  `shaft_limits_mm`. The two entries of `clearance_range_mm` use the smallest hole minus
  the largest shaft and the largest hole minus the smallest shaft.

For example, send this measured case to `cad_call` without creating CAD geometry.

```json
{"op":"fit.check","params":{"basis":"measured","nominal_mm":10,
 "hole_readings_mm":[10.004,10.010],"shaft_readings_mm":[9.989,9.993],
 "hole_variation_mm":0.001,"shaft_variation_mm":0.001,
 "axis_offset_mm":0.002,"min_radial_gap_mm":0.003}}
```

The smallest allowed bore is 10.003 mm and the largest shaft is 9.994 mm.
Half their difference minus 0.002 mm gives 0.0025 mm radial clearance. Both
size checks pass and the 0.003 mm radial requirement fails. Use `radial_margin_um`
to see the −0.5 µm shortfall even when millimetre display rounding hides it.

The 10 mm example above shows why the choice matters. The 72-sided bore has a fitted
diameter of 10 mm, yet the distance across the flats is 10 × cos(π/72) ≈ 9.990482 mm.
The shaft has a fitted diameter of 9.992 mm. A fitted gap of 0.008 mm can coexist with
a negative lower bound on the faceted clearance. The default check reports `W_ESTIMATE`
when facets extend beyond a passing size interval. Use `basis="surface"` to test them.

For a higher-resolution example, pass this payload to `cad_call` in a scratch workspace.

```json
{
  "op": "fit.check",
  "params": {
    "hole": "fixture:tube:id_mm=10.008,segments=256::tube.inner",
    "shaft": "fixture:cylinder:r_mm=4.995,segments=256::cylinder.wall",
    "fit": "H7/g6",
    "nominal_mm": 10,
    "basis": "surface",
    "hole_variation_mm": "3 um",
    "shaft_variation_mm": "2 um"
  }
}
```

Both size checks pass for these inputs. The fitted gap is 0.018 mm and the conservative
range is approximately 0.01225 to 0.02375 mm. Use `cad_show` on
`data.clearance_range_mm` for full precision. Radial extrema can occur at different
angles or heights. This range cannot determine the actual assembled gap, alignment,
surface texture, temperature response or physical process variation. Use assembly checks
for placement and measured production data for manufacturing decisions.

### Check an allowance for parallel axes

`hole_margin_mm` and `shaft_margin_mm` are the smallest signed distances to the
diameter limits. A negative margin indicates an overrun. A passing pair of size
checks can still leave too little room for a displaced shaft.

Use `axis_offset_mm` for a known bound on the separation of two parallel axes.
This is a radial distance. The default is zero. The calculation halves the two
diametral clearance limits, then subtracts the full offset from the lower bound
and adds it to the upper bound. Use `basis="surface"` when the entire faceted
surface matters. Inspect `radial_gap_range_mm` alongside the original diametral
`clearance_range_mm`.

To require a minimum radial gap, pass `min_radial_gap_mm`. The following example
uses the fitted diameters. Send it to `cad_call` in a scratch workspace.

```json
{
  "op":"fit.check",
  "params":{
    "hole":"fixture:tube:id_mm=10.008::tube.inner",
    "shaft":"fixture:cylinder:r_mm=4.995::cylinder.wall",
    "nominal_mm":10,
    "axis_offset_mm":0.006,
    "min_radial_gap_mm":0.004
  }
}
```

The fitted diameter difference is 0.018 mm. Half of that is 9 µm. Allowing
6 µm of offset leaves 3 µm on the narrow side. The two size checks pass, but
`radial_margin_mm` is −0.001 mm and the clearance requirement fails. With no
radial requirement only the diameter checks determine the verdict. An offset
allowance does not measure actual axes, tilt, wear or assembly contact. Use
`measure.distance` on positioned surfaces and `asm.interference` to check the
placed geometry. Retrieve small values at full precision with `cad_show`.

### Fit table sources

Numbers come from [ISO 286-1:2010 and its corrigendum](https://www.iso.org/standard/45975.html)
and ISO 286-2:2010. The table includes special size bands and the corrected ef deviation.
For sizes above 3 mm the delta rule adjusts K, M and N through grade 8, and P through ZC through grade 7.
The M6 exception above 250 through 315 mm has an upper deviation of −9 µm.
See the [independent deviation chart](https://mechsheet.com/tolerance/fundamental-deviations/)
and [preferred fit pairs](https://amesweb.info/fits-tolerances/preferred-tolerances-table.aspx).
Use the applicable edition of the standard and the drawing to resolve production requirements.

## Calculate a stack

```python
from cad_for_ai import call

chain = [
    {"name": "bore", "nominal_mm": 25, "plus_mm": "21 um"},
    {"name": "pin", "nominal_mm": 24.993, "minus_mm": "13 um", "dir": -1},
]
for method in ("worst", "rss", "mc"):
    result = call("fit.stackup", chain=chain, method=method, seed=0).unwrap()
    print(method, result.data["min_mm"], result.data["max_mm"], result.data["contributions"])
```

The worst-case gap is 0.007–0.041 mm. The statistical methods assume independent variables centered at
the midpoint of each tolerance zone. Give both deviations as positive magnitudes. Missing deviations are
zero. Use `dir=-1` to subtract a dimension. `nominal_mm` in the result is the signed sum of the drawing
dimensions, which can differ from the expected process mean.

- `worst` adds interval half-widths. Its contribution percentages represent shares of the total width.
- `rss` takes the root of the sum of variances. It returns the mean plus or minus `sigma` standard deviations.
  By default a normal link's tolerance half-width is three standard deviations. With `dist="uniform"` the
  standard deviation is the half-width divided by the square root of three.
- `mc` draws 100,000 samples by default. The lower and upper results are the 0.135th and 99.865th percentiles,
  also available as `p00135_mm` and `p99865_mm`. The draw count is 1,000 to 2,000,000. Reuse a nonnegative seed
  to reproduce the sample. Normal draws are unbounded. Both statistical methods report variance shares.

For a revision with dimension intents, pass `model` and `intents=["id1", "id2"]` instead of `chain`.
A single curved target supplies diameter by default. Two targets supply minimum distance. The operation
remeasures the current geometry and reads the tolerances and directions from those intents.

### Include a position zone

In [fit.gdt_stack](../ops/fit.gdt_stack.md), add
`{"name":"bore","position_d_mm":0.2}` as a separate link. Its maximum
contribution along the chain is 0.1 mm in each direction. Two 10 ± 0.1 mm
dimensions plus that zone give a worst-case interval of 19.7 to 20.3 mm.
Review the individual `zones` and `contributions` tables. Use `dir=-1`
for a subtracted dimension. Method `rss` assumes independent links and
uses the distribution convention of `fit.stackup`. Material modifiers
and datum shifts are outside this one-dimensional model.

## Check printer allowances

```sh
cadforai fit.print_clearance printer=printer:fdm_generic_0.4 joint=pip_radial
cadforai describe print.fit_gauge
```

The first returns a **0.35 mm one-sided radial gap**. The printer profile supplies separate `sliding`,
`running`, `press`, `snap`, `pip_radial`, `pip_face` and `pip_bridge` values. Record both `clearance_mm`
and `source`. Check the actual printer and material with a fit gauge before committing to the allowance.

## Inspect a bent sheet and the flat pattern

```sh
cadforai check.sheet model=fixture:part_sheet_l sheet=sheet:steel_2mm
cadforai sheet.unfold model=fixture:part_sheet_l --save blank
cadforai check.laser target=blank
cadforai check.rules model=blank pack=laser.basic
```

The example bracket has one 2 mm inside bend radius and a shortest straight leg of 16 mm. The unfolded
blank has one closed cut outline with length 113.425 mm. The bend line is excluded. The default 2D
profile illustrates the geometry and timing workflow. For production replace it with a profile calibrated
to the stock, thickness and machine.

**Sheet inspection.** Use a reference shell from `sheet.base`, `sheet.flange` or `sheet.from_solid`.
A plain solid gives `E_KERNEL_MISMATCH` with a conversion suggestion. Generic rules use thickness *t*,
an inside radius of at least *t*, straight reach of 4*t*, hole diameter of *t*, opening to free edge of
2*t* and opening to bend tangent of 2.5*t* plus the actual inside radius. Supply a sheet profile for
shop-specific limits. Straight reach uses projected outer vertices. Holes use inner wires on the planar
face and the diameter check applies to round openings. Relief checks probe whether material continues
past a fold end. They do not measure notch shape or verify tooling access.

The summary and `checks` give the worst margin for each rule. Ask for
`detail="full"` or use `cad_show` with `path="data.measurements"` to see every measured
bend, flange, diameter and clearance. The table contains the metric, measured value,
limit, signed margin, face reference and location. A negative margin indicates a
failed minimum. Inspect all the corresponding findings when planning a revision.
For example, two small holes near a free edge can give two diameter findings and
two distance findings. Correcting only the smallest hole can leave the other failures.

The diameter check accepts a full circle made of arcs with the same centre and radius.
It ignores open arcs and rounded slot ends. A stock mismatch produces a separate
`SHEET_THICKNESS` finding. The `sheet` field identifies the chosen stock profile or
is null when using geometric defaults.

`tightest_rule` and `tightest_margin_mm` identify the smallest signed margin among
the dimensional feature rows. They are null when there are no applicable features.
Check thickness and reliefs separately. Compare the model's `model_k_factor` to
`profile_k_factor` before unfolding. Selecting a profile leaves the model unchanged.
A profile neutral-axis fraction outside 0 through 1 is invalid.

For a measured neutral axis, set `shop_k_factor` to override the profile for
comparison only. Use `allowance_tolerance_mm` for the largest permitted
absolute change per bend. The `bend_allowances` table lists the model and
shop lengths plus the signed change. Each uses the trimmed bend angle in
radians times (inside radius + K × thickness). Changing K from 0.5 to 0.325
on a 90° bend in 2 mm stock shortens that allowance by 0.550 mm. A 0.3 mm
limit fails. Use `sheet.unfold` to review the resulting layout before cutting.

**2D cut inspection.** `check.cut2d` is an alias for `check.laser`. Pass a sketch, flat drawing
or solid. The operation picks the first nonempty layer among CUT, SECTION and VISIBLE. A solid defaults
to the mid-plane of its thinnest bounding dimension, preferring Z for ties. Specify e.g. `plane=plane:z=1`
to fix the section. A slice cannot prove a part has constant thickness.

Look at `verdict`, `checks` and `findings`. Open paths, repeated segments, crossings and narrow gaps
need attention. Repeated segments include reversed copies. Curves are sampled for path matching and
gap estimates. `min_feature_mm` measures whole outline widths. `min_web_mm` includes contour spacing
and sampled narrow necks detected by shrinking a concave outline. These tests can miss local details
and partial overlaps. A metric of `null` means there was no matching measurement.

`remaining_web_mm` subtracts one full kerf from the minimum centre-line separation.
Each facing cut removes half of a symmetric kerf. For example, 0.75 mm between
paths and a 0.2 mm kerf leave an estimated 0.55 mm. A zero or negative estimate
raises `LASER_WEB_CONSUMED`. Without a measurable web, the estimate stays null.
This assumes the supplied centre lines are the final tool paths. Check the actual
compensation and material behaviour before relying on that estimate. Negative
cutting limits, nonpositive stock thickness and nonpositive speed are rejected.

The generic `cut2d:co2_60w_generic` profile assumes a 0.2 mm kerf. Alternative planning profiles use
`cut2d:co2_60w_acrylic_3mm`, `cut2d:co2_60w_plywood_3mm`, `cut2d:co2_60w_mdf_3mm` or
`cut2d:co2_60w_cardboard_2mm`. `est_time_s` is cut length divided by profile speed plus one pierce
time per joined path. It excludes repositioning, acceleration and setup. Missing timing inputs give
`null`. These example estimates are for planning. No cutting instructions are generated.

### Nest several parts on stock

Use [nest.rect](../ops/nest.rect.md) for a quick layout based on bounding
rectangles. Use [nest.true_shape](../ops/nest.true_shape.md) for outlines
that can interlock. Each entry in `parts` is one copy. Repeat a pinned
reference for more copies. The example uses these parameters with
`nest.true_shape` in a fresh workspace.

```json
{
  "parts": [
    "fixture:right_wedge", "fixture:right_wedge", "fixture:right_wedge", "fixture:right_wedge",
    "fixture:right_wedge", "fixture:right_wedge", "fixture:right_wedge", "fixture:right_wedge"
  ],
  "sheet_mm": [120,120], "gap_mm": 2, "rotations": 4, "save_as": "nested"
}
```

Eight 50 × 50 mm right triangles fit on one sheet with 2 mm between parts
and to stock edges. Their net area is 10,000 mm², about 69.44% of the stock.
Bounding rectangles need two sheets. Zero clearance allows shared edges and
is useful for a mathematical comparison. Choose a production clearance
that allows for the tool, fastening and the required material web.

The inputs can be closed sketches, unframed `CUT` or `OUTLINE` contours,
sheet models or solid footprints. Sheet models are unfolded. Other solids
are projected along Z, so orient them first. Curves use polygonal chords.
Parts are sorted by area, then placed at corner and outline contacts.
Rectangle packing tries a quarter turn. True-shape packing tries the given
number of evenly spaced angles. The search is deterministic and heuristic.
It can use more stock than a manually optimized layout.

Check `placed`, `sheets`, `min_edge_mm`, `min_gap_mm` and
`utilisation_ratio`. The pair clearance is null if each sheet has at most
one part. The placement table gives the zero-based part index, one-based
sheet, counterclockwise rotation about the origin and subsequent translation
in millimetres. Each `SHEET_n` layer has its own origin at the stock's
lower left. **Isolate one layer at a time** before cutting. For a two-sheet
layout export the first with `io.write` and
`layers={"SHEET_1":"CUT","SHEET_2":""}`. Reopen using `io.read` with
`as_kind="flat"`. No kerf or lead-ins are applied by the packer.

### Cutting bed and stock limits

Supply `kerf_range_mm` bracketing the profile value to include measured variation.
The larger kerf controls `worst_web_mm`. Use `min_remaining_web_mm` to require
material after cutting. If no web was measurable, the requested check stays
incomplete. The nominal estimate remains available as `remaining_web_mm`.

Pass `stock_mm=[width,height]` for the actual blank. `required_stock_mm` adds
the largest cut width and twice `edge_margin_mm` to each centre-line extent.
A 50 mm square with 0.25 mm maximum kerf and a 2 mm margin needs 54.25 mm per
side. A blank can fail `fits_stock` even when the path fits the machine bed.
This assumes symmetric removal and the current orientation.

The `cut2d` profile can specify `bed_mm` as two positive dimensions and
`max_thickness_mm` as a positive stock limit. Review `data.cut2d` before using the
result. Without a bed size, `fits_bed` and the turn suggestion are null.

`size_mm` measures cutting path centre lines in the drawing plane. It excludes
construction geometry. The extents include the true extrema of circular entities
for each tested direction. `bed_excess_mm` is the current overshoot. For a 40 × 20 mm
rectangle on a 24 × 45 mm bed, the current orientation exceeds X travel by 16 mm.
The check fails and suggests a 90° turn in `fits_bed_rotated_deg`. Recheck the
rotated drawing. The search steps by one degree. Kerf width, hold-downs, material
around the contour and edge margins still require additional space.

Pass `thickness_mm` to specify the actual stock. For a solid or a drawing with
known thickness, `stock_thickness_mm` reports the value used. If a maximum is
specified and the thickness is unavailable, the verdict is `incomplete` unless
another rule fails. Thickness equal to the maximum is accepted. A higher value
produces a `LASER_THICKNESS` finding.
