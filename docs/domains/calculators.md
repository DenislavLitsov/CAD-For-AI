# Mechanical calculators for CAD agents

Use these calculators to compare dimensions, choose a starting design or check a result independently.
They operate on numbers and named material profiles. They do not require a saved model, a geometry kernel
running in a separate application or an external solver. For existing geometry, measure its dimensions or use
`measure.section` first. Use [assemblies](assemblies-and-calculators.md) to check clearance through motion.

## Choose a calculation

| Question | Tool | Read first |
| --- | --- | --- |
| What are the section properties about x and y? | `calc.section` | `ixx_mm4`, `iyy_mm4`, `centroid_mm` |
| How far does a loaded beam bend? | `calc.beam` | `max_deflection_mm`, `max_stress_mpa` |
| What compressive load causes ideal buckling? | `calc.column` | `critical_load_n`, `slenderness` |
| How much does a shaft twist? | `calc.torsion` | `twist_deg`, `max_shear_mpa` |
| How much will a thin cover bow under pressure? | `calc.plate` | `max_deflection_mm`, `max_stress_mpa`, `governing_limit` |
| Will the clip meet its specified strain limit? | `calc.snap_fit` | `verdict`, `strain_pct`, `mating_force_n` |
| What preload follows from a known tightening torque? | `calc.bolt` | `preload_n`, `utilisation_ratio`, `preload_margin_n` |
| What pressure follows from a specified interference? | `calc.press_fit` | `pressure_mpa`, `hub_hoop_stress_mpa` |
| What is the shaft spacing for a spur gear pair? | `calc.gear_pair` | `center_distance_mm`, `contact_ratio`, `coupling_ratio` |
| What is the compression spring rate? | `calc.spring` | `rate_n_per_mm`, `solid_length_mm` |
| How long is a bearing rated to run? | `calc.bearing_life` | `l10_rev`, `l10_h`, `reliability_pct` |
| How close is a cycle to an endurance criterion? | `calc.fatigue` | `safety_factor`, `yield_factor`, `mean_used_mpa` |
| Is pin shear or projected bearing stress higher? | `calc.pin` | `shear_stress_mpa`, `bearing_stress_mpa`, `utilisation_ratio` |
| What direct shear acts on a weld? | `calc.weld` | `throat_mm`, `throat_area_mm2`, `shear_stress_mpa` |
| How much material should I include in a bend? | `calc.bend_allowance` | `allowance_mm`, `deduction_mm` |
| How much does this dimension grow as it heats? | `calc.thermal_expansion` | `delta_mm` |
| How can I evaluate a formula or compare an answer with a limit? | `calc.expr` | `value` |

For CLI use, start with `cadforai describe calc.beam`. For MCP, call `cad_call` with the operation name in
`op` and the input object in `params`. This example returns a 2 mm tip displacement and a 6 MPa bending stress.

```json
{
  "op": "calc.beam",
  "params": {
    "case": "cantilever_end",
    "length_mm": "10 cm",
    "load_n": 10,
    "e_mpa": "2 GPa",
    "section": {"shape": "rect", "dims": {"b_mm": 10, "h_mm": 10}}
  }
}
```

Check `ok` before using `data`. If a `verdict` exists, examine it separately. The bolt and snap calculators
can run successfully and still flag a failure against a limit. Read `warn` for assumptions that merit review.
Stated numerical accuracy applies to arithmetic within the model. Actual performance depends on material
data, geometry, processing and boundary conditions. These results cannot certify a part for service.

## Beam dimensions and units

Use positive dimensions in millimetres or unit strings such as `"1 in"`. Loads use newtons, moduli and stresses
use MPa, torques use N mm and line loads use N/mm. For each profile-aware tool either supply the relevant
constant or set `material` to an explicit profile such as `"material:steel_generic"`. Otherwise the configured
material may be used. Tell the human which properties, units and load cases you assumed.

The example below varies only height. Halving it reduces the second moment eightfold. Use the full
precision Python result inside a calculation. Displayed JSON fields may be rounded.

```python
from math import isclose

from cad_for_ai import call

for height, expected in [(10, 2), (5, 16)]:
    dims = {"b_mm": 10, "h_mm": height}
    section = call("calc.section", shape="rect", dims=dims).unwrap().data
    beam = call(
        "calc.beam",
        case="cantilever_end",
        length_mm=100,
        load_n=10,
        e_mpa=2000,
        i_mm4=section["ixx_mm4"],
        c_mm=height / 2,
    ).unwrap()
    assert isclose(beam.data["max_deflection_mm"], expected)
    print(height, beam.data["max_stress_mpa"])
```

The 16 mm result warrants a large-deflection analysis. The calculator assumes a prismatic, linearly elastic
Euler–Bernoulli beam. Its results are magnitudes. Use `load_n` for `cantilever_end`, `simple_center` and
`fixed_center`. Use `w_n_per_mm` across the full span for `cantilever_udl`, `simple_udl` and `fixed_udl`.
The two fixed cases clamp both ends. The cantilever end slope is taken at the free tip.

### Cross sections

| `shape` | Required `dims` keys |
| --- | --- |
| `rect` | `b_mm` (width), `h_mm` (height) |
| `circle` | `d_mm` (diameter) |
| `tube` | `od_mm` and either `id_mm` or `t_mm` |
| `rect_tube` | `b_mm`, `h_mm`, `t_mm` |
| `i`, `channel`, `angle` | `b_mm`, `h_mm` and either `t_mm` or both `tw_mm` (web), `tf_mm` (flange) |

Dimensions are overall dimensions. `centroid_mm` is measured from the lower left of the bounding rectangle.
The channel opens right. Angle legs extend right and up. Axes pass through the centroid with x horizontal.
`zx_mm3` and `zy_mm3` use the farther extreme fiber. The beam's `section` option loads about x. For an
unsymmetric angle, determine the principal axis and supply `i_mm4` and `c_mm` only for bending about that axis.

## Compression, torsion and pressure

```python
from math import isclose

from cad_for_ai import call

bar = call("calc.section", shape="circle", dims={"d_mm": 20}).unwrap().data
column = call(
    "calc.column",
    length_mm=1000,
    i_mm4=bar["ixx_mm4"],
    area_mm2=bar["area_mm2"],
    material="material:steel_generic",
).unwrap()
assert isclose(column.data["critical_load_n"], 16278.3, abs_tol=0.1)
shaft = call(
    "calc.torsion",
    shape="circle",
    dims={"d_mm": 10},
    torque_nmm="10 N*m",
    g_mpa=79300,
    length_mm=100,
).unwrap()
assert isclose(shaft.data["twist_deg"], 0.736, abs_tol=0.001)
plate = call("calc.plate", case="ss_rect_uniform", a_mm=100, b_mm=100, t_mm=2, pressure_mpa=0.01, e_mpa=70000).unwrap()
assert plate.data["solution"] == "levy"
assert isclose(plate.data["max_deflection_mm"], 0.07921588, abs_tol=1e-7)
```

- **Column.** Supply the least second moment for an ideal straight column under concentric compression.
  Effective length is `k_factor * length_mm`. The default factor 1 assumes pinned ends.
  [Johnson–Euler theory](https://engineeringlibrary.org/reference/simple-column-analysis-air-force-stress-manual)
  switches to the Johnson parabola below the transition slenderness when yield stress is known.
  `johnson_load_n` is null outside that range or without yield data.
- **Torsion.** The sign of torque determines twist direction. For `circle` and `tube`, the torsion constant
  equals the polar area moment. For `rect`, `calc.torsion.j_mm4` uses the
  [Saint-Venant series](https://un.uobasrah.edu.iq/lectures/14513.pdf#page=26) for unrestricted warping.
  `calc.section.j_mm4` always returns the polar moment, Ixx + Iyy.
- **Plate.** For rectangles pass both sides, in either order. For circles set `a_mm` to the **radius** and
  omit `b_mm`. Choose `ss_rect_uniform`, `fixed_rect_uniform`, `ss_circ_uniform` or `fixed_circ_uniform`.
  Avoid applying these estimates to thick plates or large displacements. The response names
  the solution actually used. Read the assumptions before interpreting a stress value.

### Choose the plate solution

| Support and shape | Default `solution` | Calculation |
| --- | --- | --- |
| Simply supported rectangle | `levy` | Solve the centre deflection and short-span bending moment with an odd sine series. The maximum is estimated from the centre. Negative Poisson ratios trigger a warning to inspect other locations. |
| Fixed rectangle | `roark` | Interpolate tabulated coefficients in long-to-short aspect ratio and use inverse aspect toward the infinite-strip limit. |
| Fixed or simply supported circle | `kirchhoff` | Apply the boundary conditions at the outer radius. The stress calculation compares radial and circumferential bending at the centre and rim. |

Use `solver="auto"` unless reproducing a specific calculation. With `solver="table"` either
rectangle uses the earlier [Roark coefficient interpolation](https://universitynanosat.org/downloads/resources/nanosatellite-program-expert-area-telecons/17%20UNP%20EAT%20Structural%20Design%20Analysis.pdf#page=85).
The table uses a Poisson ratio of 0.3. Deflection scales with rigidity, and the simply supported
moment includes a correction for transverse curvature. `solver="levy"` requires a simply
supported rectangle. Circular cases use `auto`.

The [rectangular plate solution](https://libra.unine.ch/server/api/core/bitstreams/5937fcdb-7a3c-46b1-a06b-6c646cedef7f/content#page=50)
can be evaluated with either Lévy’s single series or Navier’s double series. The tests compare the
two across 28 aspect-ratio and Poisson-ratio combinations, both span orders and both pressure signs.
For a 100 × 240 × 2 mm rectangle at 0.01 MPa, E = 70,000 MPa and ν = 0.3, the default gives
0.220043 mm and 16.682922 MPa. The table gives 0.214286 mm and 16.287 MPa.

For the [circular boundary conditions](https://imechanica.org/sites/default/files/4_Bending%20of%20plates.pdf#page=13),
the validation solves the deflection polynomial and evaluates both moments at the centre and edge.
For a simply supported circular plate with ν below −1/3, the circumferential bending stress
at the rim exceeds the central value. These tests check the equations. Real supports, local
concentrations and nonlinear deformation can change the peak stress.

### Check the plate assumptions

Pass `stress_limit_mpa`, `deflection_limit_mm` or both to screen a plate. The
calculation inverts each linear response, even at zero applied pressure.
`pressure_limit_mpa` is the smallest positive threshold, including displacement
of half the thickness. `governing_limit` identifies that threshold. Negative
`pressure_margin_mpa` means the input magnitude exceeds it. A thick plate or
a simply supported rectangle with negative Poisson ratio needs further analysis.
These cases omit the pressure estimate. Check `verdict` before using any limit.

For example, send this to `cad_call` for a 50 mm radius clamped disk.

```json
{"op":"calc.plate","params":{"case":"fixed_circ_uniform","a_mm":50,"t_mm":2,
 "pressure_mpa":0.02,"e_mpa":70000,"stress_limit_mpa":7.5,"deflection_limit_mm":0.1}}
```

The stress limit controls at 0.016 MPa. This is a linear bending screen using the
supplied material and support assumptions. It cannot certify a pressure vessel.

Read `deflection_ratio` (displacement divided by thickness) and `thickness_ratio`
(thickness divided by the shorter rectangular span or circular diameter). The flags
`large_deflection` above 0.5 and `thick_plate` above 0.1 identify which assumption the
input exceeded. Either flag makes the estimate `incomplete`. These screening limits
belong to this calculator. A small arithmetic error bound on an analytic solution
does not validate the physical model. Check the boundary conditions and loading.

## Joints, fits and torque

```python
from math import isclose

from cad_for_ai import call

arm = dict(length_mm=10, thickness_mm=1, width_mm=5, e_mpa=2000, strain_limit_pct=2)
snap = call("calc.snap_fit", **arm, deflection_mm=1).unwrap()
assert isclose(snap.data["allowed_deflection_mm"], 1.34) and snap.verdict == "pass"
assert snap.data["separation_force_n"] is None
bolt = call("calc.bolt", size="M6", grade="8.8", torque_nmm="10 N*m", k_factor=0.2).unwrap()
assert isclose(bolt.data["preload_n"], 8333.33, abs_tol=0.01)
joint = call(
    "calc.press_fit",
    shaft_d_mm=20,
    hub_od_mm=40,
    interference_mm=0.02,
    length_mm=10,
    e_shaft_mpa=210000,
    e_hub_mpa=210000,
).unwrap()
assert isclose(joint.data["pressure_mpa"], 78.75)
```

- **Snap fit.** `strain_limit_pct=2` means 2%. Pass the travel that the catch needs, usually the depth of the
  undercut, as `deflection_mm`. Without it the strain is not judged: the verdict is `incomplete`, and the reply
  gives `allowed_deflection_mm` and the forces at that travel. The
  [rectangular cantilever model](https://fab.cba.mit.edu/classes/S62.12/people/vernelle.noel/Plastic_Snap_fit_design.pdf#page=9)
  uses a 0.67 deflection factor and secant modulus. A null sliding force means the ramp is self-locking in
  this friction model. The default 90° release ramp locks. A locked entry or excessive strain fails a check.
  Read `entry_locked` and `release_locked` separately. The signed `remaining_deflection_mm` is the
  allowed travel minus the evaluated travel. A negative value means the strain limit was exceeded.
  For a removable clip pass `require_release=true`. A self-locking return angle then fails
  `calc.release_possible`. `locking_angle_deg` gives the threshold. `entry_margin_deg` and
  `release_margin_deg` subtract each supplied ramp angle from it. Check the lock flags at
  the boundary because display rounding can hide a small difference.
  This estimate assumes a slender arm and small displacement. If travel or thickness reaches the
  arm length, the operation reports a warning and an incomplete verdict unless a check already fails.
- **Bolt.** Pass exactly one of `torque_nmm` or `preload_n`. Supply the nut factor for the actual finish and
  lubrication. The 0.2 default is illustrative. `load_n` is additional axial tension assigned to this bolt.
  The proof check uses the sum of preload and this tension, the ISO metric tensile area and the selected
  property class. Compare `axial_stress_mpa` to `proof_stress_mpa`. A negative `proof_margin_n`
  means the assigned axial force exceeds the proof load.
  Stainless grades use 0.2% proof stress. The calculation excludes fatigue, joint stiffness,
  shear and unprovided variations. See [standard parts](standard-parts-and-fits.md) for sizing and table data.
- **Press fit.** Use **diametral** interference. `shaft_id_mm=0` means solid. The
  [Lamé fit model](https://www.faculty.fairfield.edu/wdornfeld/ME311/MEEG3311MachineDesignNotes08.pdf#page=11)
  assumes smooth, open-ended, elastic cylinders with uniform contact. Check stresses against actual yield
  data. Holding force and torque are separate friction limits, each with the other load absent.

### Check a range of insertion and release forces

Pass `friction_range=[low,high]` enclosing `friction_ratio` to `calc.snap_fit`.
The entry and return ramps use the same coefficient for a given case. Each force
increases with friction up to self-lock. If the high end locks, the corresponding
range is null. Inspect `entry_lock_possible` and `release_lock_possible` as well as
the nominal result. A locked entry fails. A locked return fails when
`require_release=true`. With `max_mating_force_n` the check uses the greatest
insertion force. Without `deflection_mm` that is the force at the allowed travel, so
only a budget above it is reported as met. For a permanent clip the release force is still available if
finite. Use measured friction and strain data for the relevant material, direction
and operating conditions. The model describes a single stroke and excludes wear.

### Vary the nut factor

Provide `k_factor_range=[low,high]` enclosing the nominal `k_factor` to test sensitivity
to the assumed factor. Use a range established for the actual joint when available.

- With a specified torque, less friction in this model gives a higher preload.
  `preload_range_n` returns the minimum first. `worst_utilisation_ratio` uses the
  largest preload plus `load_n`. The worst-case check can fail while the nominal
  check passes. Inspect `min_proof_margin_n` and the overall verdict.
- With a specified preload, the preload stays fixed and `torque_range_nmm` gives the
  corresponding range of torque estimates. Load, grade and pitch stay the same.
- For a range of applied torques, provide `torque_range_nmm` enclosing `torque_nmm`.
  The smallest torque and largest K control the minimum preload. The opposite
  combination controls proof use. `min_preload_n` checks the smallest initial tension.
  With a 6 mm diameter, 5,400 to 6,600 N mm and K from 0.15 to 0.25, the lower
  preload is 3,600 N. A 4,000 N minimum fails by 400 N despite a nominal 5,000 N.
  K and torque vary independently. Use a separate joint model for clamp loss.
- Omitting both ranges keeps the single nominal calculation. No unspecified
  uncertainty is inferred. This supplies no tightening procedure.

This example deliberately crosses the proof limit at one end of the range.

```python
from math import isclose
from cad_for_ai import call

trial = call("calc.bolt", size="M6", torque_nmm=9000, k_factor=0.2, k_factor_range=[0.12, 0.25])
report = trial.unwrap()
low, high = report.data["preload_range_n"]
assert isclose(low, 6000) and isclose(high, 12500)
assert report.data["proof_margin_n"] > 0 > report.data["min_proof_margin_n"]
assert trial.verdict == "fail"
```

## Gears and springs

For `calc.gear_pair`, optionally pass `min_contact_ratio` and a pair of positive
`stress_limits_mpa` in driving and driven gear order. Stresses need a torque.
Both returned torque limits use the **input** shaft as their reference. The
smaller magnitude selects `limiting_gear` (1 or 2). For example, module 2,
20 and 30 teeth, a 10 mm face and limits of 20 and 10 MPa give thresholds of
2,576 and 1,436 N mm. Either torque direction at 1,500 N mm exceeds the second
limit by 64 N mm. The ideal calculation omits root modifications, wear and
dynamic loading. Undercut risk makes a requested screen incomplete unless
another check already fails.

```python
from math import isclose

from cad_for_ai import call

pair = call("calc.gear_pair", module_mm=2, teeth_1=20, teeth_2=40, width_mm=10, torque_nmm=1000).unwrap()
assert pair.data["center_distance_mm"] == 60
assert isclose(pair.data["contact_ratio"], 1.6352, abs_tol=0.0001)
spring = call("calc.spring", wire_d_mm=1, mean_d_mm=10, active_coils=10, free_length_mm=20, g_mpa=79300).unwrap()
assert isclose(spring.data["rate_n_per_mm"], 0.99125)
```

The external spur pair uses unshifted full-depth teeth. `ratio` is the driven tooth count divided by the driver
tooth count. For parallel joint axes pointing the same way, feed `coupling_ratio`
directly to the [assembly coupling](assemblies-and-calculators.md). It equals
`-1 / ratio`. For example, an 18-tooth pinion and a 36-tooth wheel give a ratio
of 2 and a coupling of −0.5. Both signs matter. Contact ratio follows the
[path of contact divided by base pitch](https://ntrs.nasa.gov/api/citations/19830011874/downloads/19830011874.pdf#page=9).
For a torque applied to gear one, the larger nominal root stress comes from the smaller tooth count, using
[20° Lewis factors](https://rbb.union.edu/courses/MER419/content/data/Lectures/MER419%20L20%20Spur%20Gear%20Fatigue.pdf#page=2)
interpolated by tooth count up to 400, then by inverse count to the rack value. This estimate needs 12 or more
teeth per gear and omits dynamic loading, fatigue and stress concentrations.

`gear_stresses_mpa` lists the two stresses in input order. `lewis_stress_mpa` is their maximum.
`tangential_force_n` is the magnitude at the pitch line. `radial_force_n` is the separating
component and `normal_force_n` the resultant along the ideal line of action. All three are
magnitudes. Without torque, the forces and stresses are null. `contact_path_mm` divided
by `base_pitch_mm` gives the ideal contact ratio. Match the latter length to the base pitch
from both generated `std.gear` solids. `undercut_risk` compares the smaller tooth count against the ideal full-depth limit.
Under that condition, inspect the actual generated teeth before relying on the estimate.

For compression springs, enter the wire centerline diameter and active turns. The
[end treatment](https://eis.hu.edu.jo/ACUploads/10526/CH%2010.pdf#page=3) determines the ideal solid height.
Add 2 to the active turns for `closed_ground`, 3 for `closed` or 1 for `open`, then multiply by wire diameter.
`stress_at_solid_mpa` is the Wahl-corrected shear at coil bind. Verify the stress and operating travel separately.
If a material lacks a shear modulus, the calculator uses E / (2 (1 + ν)) for an isotropic material.

### Check an installed spring

Set `compression_mm` to the amount of travel already used. Both operations accept this
setting, with zero as the default. Keep the original free height in `free_length_mm`.
`calc.spring` evaluates ideal linear force and Wahl-corrected shear up to theoretical
coil bind. `std.spring` requires a positive gap above bind so adjacent turns remain
separate. It builds a fixed-diameter envelope without solving contact or deformation.

```python
from math import isclose
from cad_for_ai import call

geometry = dict(wire_d_mm=1, mean_d_mm=10, active_coils=10, free_length_mm=20, compression_mm=3)
case = call("calc.spring", g_mpa=79300, **geometry).unwrap().data
shape = call("std.spring", **geometry).unwrap()
assert case["working_length_mm"] == shape.data["working_length_mm"] == 17
assert case["remaining_travel_mm"] == 5
assert isclose(case["working_force_n"], 2.97375)
print(case["working_stress_mpa"], shape.data["outer_d_mm"])
```

## Bearing life and fatigue

Use the supplier's dynamic load rating `cr_n` from `std.bearing` as `c_n` in
[calc.bearing_life](../ops/calc.bearing_life.md). Determine the equivalent dynamic
load `p_n` for the actual loading. A static rating or axial load alone can be misleading.
Pass the static rating `c0r_n` as `c0_n`.

```sh
cadforai calc.bearing_life c_n=10000 p_n=2000 speed_rpm=1000 kind=ball required_life_h=2000
```

The relation holds for loads up to half of `c_n` and up to `c0_n`
([JTEKT](https://www.jtekt.co.jp/products/bearing/en/support/bearing-knowledge/5-2000.html)).
Above that the verdict is `incomplete`, whatever life the formula gives. A 608 bearing has a dynamic
rating of 3,320 N and a static rating of 1,380 N, so 1,380 N is the largest load it can be judged for.

The [SKF basic rating life relation](https://cdn.skfmediahub.skf.com/api/public/0901d196802809de/pdf_preview_medium/Rolling_bearings_-_17000_1_EN_pdf_preview_medium.pdf#page=91)
uses a power of 3 for balls and 10/3 for rollers. In this example the load ratio is
5 and the result is 125 million revolutions, or 2,083.33 hours. L10 has a 90% reliability
basis under the rating assumptions. Assess installation, duty cycle, lubrication and
contamination separately.

[calc.fatigue](../ops/calc.fatigue.md) scales the alternating and mean stresses together.
Supply an endurance limit corrected for the component and environment. The amplitude is
half the stress range and the mean is signed. The calculation ignores any fatigue benefit
from compressive mean stress. With `yield_mpa`, it also checks the largest absolute stress
in the cycle against yield.

```json
{"op":"calc.fatigue","params":{"sigma_a_mpa":100,"sigma_m_mpa":100,"se_mpa":200,"uts_mpa":400,"yield_mpa":300,"criterion":"goodman","required_factor":1.5}}
```

The Goodman factor is 1.333 and the peak yield factor is 1.5. The fatigue requirement fails.
Soderberg uses yield in place of ultimate strength and requires `yield_mpa`.
Gerber solves the quadratic in the load multiplier. See the
[proportional loading equations](https://web.itu.edu.tr/~halit/Makel/ch07_m.pdf#page=23).
These checks omit cycle counting, cumulative damage and multiaxial fatigue.

## Pin and weld shear

- [calc.pin](../ops/calc.pin.md) distributes the load over the specified number of
  shear planes. A 5 mm pin under 100 N sees 5.093 MPa in single shear and 2.546 MPa in
  double shear. Provide total effective contact thickness for projected bearing stress.
  The material screen compares the higher of the pure-shear von Mises equivalent and the
  mean bearing stress with the same yield strength. Check `material_profile`, especially
  when the project supplies a default. Evaluate pin bending and lug failure separately.
  [Direct shear and contact area](https://pdf.lib.vntu.edu.ua/books/Springer/2021/2017_Book_IntroductionToSolidMechanics.pdf#page=184)
  describe the idealization.
- [calc.weld](../ops/calc.weld.md) divides the magnitude of direct shear by the effective
  throat area. A 5 mm equal-leg fillet 100 mm long under 10 kN has a 3.536 mm throat
  and 28.284 MPa average shear. For a full-penetration butt weld, `leg_mm` is the joined
  thickness. Use a project-specific `allowable_mpa` for a verdict. The caller must
  account for eccentricity, effective length and applicable design reductions.
  See [AISC guidance on weld sizing](https://www.aisc.org/globalassets/modern-steel/steelwise/072012_steelwise.pdf#page=3).

## Bends, temperature and formulas

```python
from math import isclose

from cad_for_ai import call

fold = call("calc.bend_allowance", thickness_mm=1, radius_mm=1, k_factor=0.33, angle_deg=90).unwrap()
assert isclose(fold.data["allowance_mm"], 2.0892, abs_tol=0.0001)
thermal = call("calc.thermal_expansion", length_mm=100, delta_c=50, alpha_per_c=23.1e-6).unwrap()
assert isclose(thermal.data["delta_mm"], 0.1155)
fits = call("calc.expr", expr="vars.growth < 0.2mm", vars={"growth": thermal.data["delta_mm"]}).unwrap()
assert fits.data["value"] is True
```

- A bend uses the inside radius, rotation **from flat** and a K-factor between 0 and 1. Add the allowance to
  the two tangent lengths or subtract the deduction from the sum of outside leg dimensions. Use one method.
- Thermal growth is signed, unrestrained and linear. `delta_c` is a temperature **change**, so `"90 F"`
  represents a 50°C increase. Use a coefficient appropriate for the temperature range.
- `calc.expr` runs the same bounded language as pipeline conditions. Use numbers, lists, arithmetic,
  comparisons and functions such as `within`, `sqrt`, `sum`, `sin` and `radians`. Literals like `1in`,
  `1.5kN` and `20MPa` are converted into the unit of the name they meet, so `l10_h >= 2000h` compares hours.
  Values of different kinds are refused, and so is a formula with two readings. `unit` tells what `value` is in, and
  is absent when a variable without a unit leaves it open. `value` keeps 12 digits, so it can go into the next calculation. See
  [units in formulas](pipelines-and-intent.md#units-in-formulas-and-limits). Variable values come from the
  supplied JSON object. The language rejects arbitrary calls, comprehensions and private attributes with
  `E_EXPR_INVALID`.
