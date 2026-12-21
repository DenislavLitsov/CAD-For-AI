# Standard parts and fits

Use `std.lookup` for dimensions, `std.hole_spec` for a drill or recess, and the part generators for
geometry. Each generator writes a reusable `models.out` reference. Reuse that reference with
`measure.bbox`, `check.solid`, `asm.create` or `io.write`. For shaft tolerances, print clearance and
tolerance chains, see [Fits and cutting](fits-and-cutting.md).

## Find a table or add a size

```sh
cadforai std.lookup table=ISO4762 key=M4
cadforai std.lookup table=iso261
cadforai std.lookup table=sheet_gauges key=16
```

The first command returns a 7 mm head diameter, 4 mm head height and 3 mm socket across flats. Read
`data.row` for a keyed query, or `data.rows.cols` and `data.rows.rows` for the whole table. The first
column supplies the key. Use a string for numeric identifiers in JSON. Consult `data.source` and confirm
the supplier's edition before specifying production tolerances. An unknown table or key returns alternatives.

- `sheet_gauges` lists [US sheet thicknesses](https://www.ljametal.com/blog/post/sheet-metal-gauge-chart-reading-the-thickness-standard).
  Gauge 16 corresponds to 1.518 mm steel, 1.291 mm aluminum or 1.587 mm stainless.
- `bolt_grades` covers [steel classes](https://standards.iteh.ai/catalog/standards/sist/c0fa227b-27f3-474b-8fbf-e3a76c57156c/sist-en-iso-898-1-2013)
  and [stainless grades](https://www.standards.iteh.ai/catalog/standards/iso/0dd603dd-eb8b-4f26-96ce-dee3518d24b2/iso-3506-1-2020).
  Select `8.8>16` above 16 mm. Class 9.8 ends at 16 mm. Stainless proof uses the 0.2% offset stress.
  The 4.8, 5.8 and 6.8 yield entries are full-size reference values for the proof ratio.

For a custom socket head, save a data-only table at `cadforai_profiles/std/x_acme_screws.json`
in the workspace. Use a supplier drawing as the source. This illustration uses invented dimensions.

```json
{
  "source": "Illustrative screw",
  "kind": "screw",
  "rows": {"M4": {"head_d_mm": 8, "head_h_mm": 4, "drive_s_mm": 3, "socket_depth_mm": 2}}
}
```

Run `cadforai std.screw standard=x_acme_screws size=M4 kernel=mesh`. The thread uses the coarse
pitch of `iso261`. Override a built-in table with the same filename to change its rows.

## Select hardware

```sh
cadforai std.screw standard=ISO4762 size=M4 length_mm=16 kernel=mesh
cadforai std.nut size=M4 kernel=mesh
cadforai std.washer size=M4 kernel=mesh
cadforai std.bearing designation=608 kernel=mesh
```

These four commands default to B-rep if you omit `kernel=mesh`. Each part starts at z=0.
The screw tip is at the origin and the drive faces +Z. Unthreaded shank length uses the table's
reference thread length, when available. `thread=cosmetic` records a thread on a smooth cylinder.
Use `thread=modelled` for an external helical thread. The `hand` parameter defaults to
`right` and also accepts `left`. It applies to both the helical shape and the cosmetic record.

Read `thread_length_mm`, `plain_length_mm` and `overall_length_mm` before selecting a face.
The first two lengths cover the shaft below the head. For example, an ISO4762 M6 screw
with a 60 mm shaft has 24 mm of thread, 36 mm of plain shank and a 66 mm overall length.
The cosmetic `thread_1` tag refers to the first 24 mm. Use the thread face or the
stored lengths to place mates. The nominal tensile area can also be checked with `calc.bolt`.

To check a fastener stack, measure `grip_mm` from the head/shank junction to the
first tapped surface, including washers. This junction is at the narrow end of a
countersunk head. Specify `tap_depth_mm` for a blind stop and `min_engagement_mm`
for a drawing requirement. With a through thread, omit the depth.

```sh
cadforai std.screw size=M6 length_mm=32 grip_mm=20 tap_depth_mm=14 min_engagement_mm=10 kernel=mesh
```

This leaves 12 mm of engagement and 2 mm to the stop. Read the verdict even
when the generated solid is valid. Zero tip clearance, a plain shoulder inside
the thread or insufficient engagement fails the check. The calculation intersects
the nominal threaded intervals. Supply usable depths after allowing for incomplete
turns. Check actual purchased hardware, seating, tolerances and stripping separately.

| Generator | Standard | Dimensions and assumptions |
| --- | --- | --- |
| `std.screw` | [ISO4762](https://lz-engineering.com/engineering-center/iso-4762/), [ISO4017](https://bomproof.ai/standard-parts/hex-head-screw-iso-4017), [ISO7380](https://cdn.standards.iteh.ai/samples/78699/a175805085534f98983d6c8aa583a5b0/ISO-7380-1-2022.pdf), [ISO10642](https://cdn.standards.iteh.ai/samples/18737/b9949b6e0b564fe4b10fb4f8f7334fb9/ISO-10642-1997.pdf) | Socket, external hex, button or countersunk. Only the countersunk length includes the head. |
| `std.nut` | [ISO4032](https://cdn.standards.iteh.ai/samples/75016/5b1f83bd2dc44fc199973e9957a75086/ISO-4032-2023.pdf), [ISO4035](https://cdn.standards.iteh.ai/samples/75019/bdc8627c7e5e456593a9c1cca4e051ab/ISO-4035-2023.pdf) | Regular or thin. Nominal bore, sharp corners. `e_mm` is the minimum over corners. |
| `std.washer` | [ISO7089](https://www.fasten.it/en/norms/norm/din_en_iso_7089), [ISO7090](https://www.fasten.it/en/norms/norm/din_en_iso_7090) | Flat or with a 45° outer chamfer one third of the thickness. |
| `std.bearing` | [ATF ball bearings](https://pub-mediabox-storage.rxweb-prd.com/exhibitor/document/exh-80aa12d3-bcac-42a1-869f-2489991bd687/1762d59a-4059-4145-b316-2e653dede737.pdf#page=7) | Annular envelope. A 608 has an 8 mm bore, 22 mm OD and 7 mm width. |

These are simplified nominal models without thread runout or detailed edge radii. Nut and screw masses
assume 7.85 g/cm³ steel. For bearings use the table mass and vendor ratings. Measuring the solid annulus
would count the voids between the balls as material.

## Shaft hardware

Use the first column of each table as the `key` in `std.lookup`. All dimensions
returned by the following operations are in millimetres. They describe nominal geometry.

| Operation | Example | Independent check |
|---|---|---|
| [std.key](../ops/std.key.md) | `shaft_d_mm=20` | 6 × 6 key, shaft depth 3.5, hub depth 2.8 |
| [std.pin](../ops/std.pin.md) | `d_mm=4 length_mm=20` | 0.63 axial chamfer length at each end, 18.74 straight shank |
| [std.retaining_ring](../ops/std.retaining_ring.md) | `d_mm=10` | 9.6 groove diameter, 1.1 groove width, 1.0 thickness |

The `din6885a` table selects round-ended Form A keys for shafts from 6 to 50 mm.
At a shared boundary the smaller range owns the endpoint. The two keyway depths
come from the [Elesa+Ganter keyway reference](https://www.elesa-ganter.com/static/technicaldata/files/DIN6885_Keyways_EN.pdf).
The defaults use one [catalogue length per size](https://live-katalog.ganternorm.com/pdf/ganter/EN/6885.pdf?dispositiontype=attachment),
including a [50 mm length for a 14 × 9 key](https://www.mbo-osswald.de/en/shop/parallel-key-din-6885-form-a-round-ended-high-sized-version-a-14x9x50-steel-bright).
The key runs along X. Supply a custom overall length if needed. Verify shaft torque,
hub engagement and tolerances before specifying the key.

The `iso2338` pin runs along Z. It has two 15° chamfers using the
[Make AG dimensional series](https://www.make-ag.ch/images/Produkte/PDF/EN/Make_DIN_EN_ISO_2338_EN.pdf).
Choose a nominal diameter from the table. The length is configurable independently
of supplier availability. Use `fit.check` when you have limits for the bore and pin.

The `din471` table covers selected external rings on shafts from 5 to 30 mm.
The [UGATU dimension sheet](https://static.ugatu.com/media/uploads/pdf/fichas-tecnicas/DIN_471.pdf)
and [Due Emme groove table](https://www.dueemmesidol.it/wp-content/plugins/dueemme-ring-docs-1/din-471-en.pdf)
give groove sizes and ring dimensions. The default mesh is seated. For the relaxed
inside diameter request `seated=false`. The eccentric band and ears approximate the envelope.
Check end distance, installation loads, lug clearance and axial load rating separately.

## Estimate seal squeeze

```sh
cadforai std.oring_groove id_mm=20 cs_mm=2 kind=face depth_mm=1.5
```

[std.oring_groove](../ops/std.oring_groove.md) treats the free ring section as a
circle and the gland as a rectangle at the same mean diameter. The example gives
25% squeeze and 2.793 mm width at the default 75% volume fill. The design assumptions
for omitted depth are 20% static radial, 12% dynamic radial and 25% face squeeze.
Adjust the depth or `target_fill_pct` explicitly. Width stays at least as large as
the free cord diameter. Inspect the returned fill and volume as well as squeeze.
The verdict checks only whether the ring is compressed. Swell, pressure, thermal
expansion, groove radii and dimensional tolerances require separate review using the
compound supplier's guidance and [Parker handbook, section 3.7](https://www.mfcp.com/hubfs/MFCP/Catalogs/parker-o-ring-handbook-catalog-ord-5700.pdf?hsLang=en-us#page=55).

## Stock lengths and mass

Use [std.extrusion](../ops/std.extrusion.md) to create a mesh along Z and calculate
area, centroid and second moments with `calc.section`. Dimensions in the profile
name are in mm. The ideal shape has sharp corners. X and Y coordinates in
`centroid_mm` start at the lower left. The output mesh is centred on the centroid.

| Profile | Dimensions |
|---|---|
| `square20`, `round16` | side or diameter |
| `rect40x20` | width × height |
| `tube20x2` | outer diameter × wall |
| `box30x20x2` | width × height × wall |
| `angle30x20x3`, `channel30x50x3`, `i30x60x3x4` | width × height × web × flange. Omit the flange dimension for a uniform wall. |

`cadforai std.extrusion profile=square20 length_mm=100 material=material:al6061`
gives 400 mm², 13,333.33 mm⁴ about X, 40,000 mm³ and 108 g for 2.7 g/cm³.
Without an explicit material, inspect `material_profile` and `density_g_cm3` for the
project default. Use `measure.mass` on a reopened mesh with the same density for comparison.

## Metric holes

`std.hole_spec` looks up dimensions in millimetres. Use a nominal size such as `M6` or `M2.5`.
`diameter_mm` is the through diameter for a recessed head and the drill diameter for a tapped hole or insert.
Only the dimensions relevant to the requested kind appear.

| Kind | Dimensions | Reference |
| --- | --- | --- |
| `clearance` (default) | Fine, medium (default) or coarse shank clearance | [ISO 273:1979](https://cdn.standards.iteh.ai/samples/4183/1a8db2e6de054d2e9bed7d40be64d6e1/ISO-273-1979.pdf) |
| `tap` | `tap_drill_mm` for cutting a coarse-pitch thread | [ISO 2306:1972](https://taurusfix.com/tools/metric-hole-sizes) |
| `cbore` | `cbore_d_mm`, `cbore_depth_mm` for an ISO 4762 socket head without a washer | [DIN 974-1, row 1](https://calibr.pro/tables/counterbore-size-chart/) |
| `csk` | `csk_d_mm` at the mouth, `csk_angle_deg` included angle for ISO 10642 | [DIN 74, form F](https://www.wuerth.de/web/de/awkg/kompetenz/din_iso_normteile/din-7991-iso-10642-senkkopfschrauben-innensechskant.php) |
| `heatset` | `heatset_d_mm`, `heatset_depth_mm` for a blind pocket | [CNC Kitchen standard inserts](https://loftsmith.com/guides/heat-set-insert-hole-size) |

```sh
cadforai std.hole_spec size=M8 fit=coarse
cadforai std.hole_spec size=M3 kind=tap
cadforai std.hole_spec size=M6 kind=cbore
```

These give a 10 mm clearance, a 2.5 mm tap drill and a 6.6 mm hole with an 11 mm counterbore 6.4 mm deep.
To cut the last hole directly, use `part.hole` with `spec=M6 kind=cbore` on a selected face. The corresponding
`part.hole` kind for a tap drill is `tapped`.

`head=auto` picks the head for the recess kind. `fit` affects only the shank clearance. Insert dimensions vary
by supplier and length, so check the specific insert before using a pocket. A missing size gives
`E_PARAM_RANGE` with alternatives. Tables under `data/std/` include sources for each size. A project can
override a table by placing its replacement in `cadforai_profiles/std/` under the same filename.

## Metric threads

```sh
cadforai std.thread spec=M6x1 length_mm=10
cadforai std.thread spec=M8x1 internal=true allowance_mm=0.1 kernel=brep
```

`std.thread` creates a solid along +Z, starting at z=0. The first call makes a threaded
rod. The second makes a cutter for an internal fine thread. Subtract it from a part to form the threaded bore.
For a cosmetic thread on an existing hole or boss, use `part.thread`.

Omit the pitch for the coarse series. The included table covers selected sizes and pitches from
[ISO 261:1998](https://cdn.standards.iteh.ai/samples/4165/ec50482690954e82931c52fdce3bc8bb/ISO-261-1998.pdf).
The returned `d_mm`, `d2_mm`, `d1_mm` and `d3_mm` are the basic major, pitch, internal minor and external
minor diameters from [ISO 724:2023](https://cdn.standards.iteh.ai/samples/85104/9815392ad8904c9aa23cf7727e7b1dde/ISO-724-2023.pdf).
`allowance_mm` moves the surface radially. A 0.1 mm allowance reduces a rod's diameter by 0.2 mm or enlarges
a bore by 0.2 mm. The reported basic diameters stay unchanged.

Use `surface_major_mm`, `surface_pitch_d_mm` and `surface_minor_mm` for the designed
diameters after applying the radial allowance. For the minor diameter a rod starts
from `d3_mm` and a bore cutter from `d1_mm`. The `turns` field includes fractional
turns. With right-hand geometry, advancing a quarter pitch while turning 90° about
positive Z preserves the mating phase. Verify the starting angle, the actual overlap
and the mesh tolerance separately. A manufacturing allowance requires measurements
of the material and process.

Set `hand=left` on both mating tools for a left-hand helix. The signed `lead_mm`
gives the advance along Z per positive turn. For M6×1 a positive quarter turn of
the left-handed rod requires −0.25 mm travel. The basic pitch remains positive.
The default mesh approximates a twisted section at the configured tessellation
tolerance. The B-rep version sweeps a spline profile with a helical guide and supports up to 128 turns.
Both have flat ends without chamfers or thread runout.

## Inch and trapezoidal screws

```sh
cadforai std.unc size=1/4-20 length_mm=20 save_as=inch_rod
cadforai std.trapezoidal spec=Tr8x2 length_mm=50 kernel=brep save_as=lead_screw
```

[std.unc](../ops/std.unc.md) looks up a [Unified coarse designation](https://reuven.tools/reference/unified-thread-dimensions/)
in `unc`, converts 25.4 mm per inch and builds a 60° rounded-root ridge. For number
sizes quote `'size=#10-24'` in a shell. The 1/4-20 designation gives 6.35 mm outside,
1.27 mm pitch and approximately 5.525 mm pitch diameter. Use a listed coarse pitch.

[std.trapezoidal](../ops/std.trapezoidal.md) uses the
[metric trapezoidal basic profile](https://www.roymech.co.uk/Useful_Tables/Screws/Trapezoidal.html)
with 30° included angle and flat crest and root. The nominal pitch diameter is the
outside diameter minus half the pitch. The nominal external root diameter subtracts
one pitch and twice the crest clearance. Tr8x2 gives 8, 7 and 5.5 mm respectively.
This explicit input is a geometry choice. Check whether a diameter and pitch are stocked.

Both operations accept `hand=left` for negative lead. These are single-start solids.
The B-rep option sweeps a transverse section along a helical guide. Mesh output samples
that motion at bounded resolution. Neither model includes a fit class, runout or end treatment.

## Gears and springs

```sh
cadforai std.gear module_mm=2 teeth=20 bore_mm=8
cadforai std.gear kind=rack module_mm=2 teeth=10
cadforai std.spring wire_d_mm=1 mean_d_mm=10 free_length_mm=20 active_coils=10
```

Both generators default to mesh. Set `kernel=brep` for spline geometry.

- The example spur has 40 mm pitch, 44 mm tip, 35 mm root and 37.588 mm base diameters.
  [Involute tooth thickness](https://www.tec-science.com/mechanical-power-transmission/involute-gear/calculation-of-involute-gears/)
  includes profile shift. `backlash_mm` subtracts thickness on this gear alone. The flanks use a
  0.000001 mm interpolation target by default. For a lighter mesh spur gear, set
  `flank_tol_mm` explicitly. The engine caps it at the configured mesh tolerance.
  Read the effective target in `accuracy.flank_tol_mm`. The mesh root and tip arcs
  use the configured tessellation tolerance. Racks and B-reps do not take this override.
  Roots extend radially below the base circle. Cutter fillets and undercut are omitted, so check the
  assembled gears for collisions. The rack runs along +X, with its pitch line at y=0 and teeth facing +Y.
  Compare `base_pitch_mm` across a mating pair. The `tip_width_mm` and `root_gap_mm`
  fields are arc lengths on a spur gear and straight distances on a rack. For the
  unshifted gears, check the centre distance and speed ratio with `calc.gear_pair`.
  For a bored spur, `rim_mm` is half the root diameter minus half the bore.
  `min_rim_mm` checks the conservative `rim_lower_mm` after the interpolation
  allowance. Small mesh rims tighten the root tolerance to keep the bore connected.
  Inspect stress and root shape separately before manufacture.
- The spring has 12 turns, 12 mm solid length and 1.8 mm nominal active pitch. Its
  [end treatment](https://www.secs.oakland.edu/~latcha/me486/ME_486_Equations.pdf#page=16) sets the
  inactive turns and solid length. Circular wire sections follow radial planes with up to 0.001 mm
  separation added at each closed end to avoid self-contact. Ground ends are clipped flat. Choose
  `free_length_mm` above coil bind. Use `calc.spring` to estimate the rate.
  The model's `active_pitch_mm` reflects the small end separations. The design
  pitch remains available as `pitch_mm`. Check the radial envelope with `outer_d_mm`
  and `inner_d_mm` and compare the available `travel_mm` with the required compression.
  The free length refers to the distance between ground end planes when the ends are ground.
  To model an installed spring, supply the same `compression_mm` to both
  [spring operations](calculators.md#check-an-installed-spring). Compare the measured
  height to `working_length_mm` and inspect `remaining_travel_mm` before using it
  in an assembly. `travel_mm` always refers to the total stroke from free height.
  `active_gap_mm` compares active pitch to wire diameter at equal angular positions.
  Add `guide_d_mm` or `pocket_d_mm` to check radial room, optionally requiring
  `min_radial_gap_mm` at both surfaces. A guide of diameter 8 mm and a pocket of
  diameter 11.2 mm around the example spring leave 0.5 and 0.1 mm respectively.
  The model holds the mean diameter fixed. Verify actual coil contact, buckling
  and fatigue separately.

## Bevel and helical gears

[std.gear_bevel](../ops/std.gear_bevel.md) makes one straight bevel gear. Enter the
module at the large end, both tooth counts, included shaft angle, face width along
the pitch cone and optional bore. Swap the tooth counts for the mating piece.

```sh
cadforai std.gear_bevel module_mm=2 teeth=20 mate_teeth=40 width_mm=10 bore_mm=6 save_as=pinion
cadforai std.gear_bevel module_mm=2 teeth=40 mate_teeth=20 width_mm=10 bore_mm=10 save_as=wheel
```

The two reference diameters are 40 and 80 mm. The cone angles are approximately
26.565° and 63.435° and both cone distances are 44.721 mm. The mesh uses a 20°
virtual spur profile on the back cone with straight generators and flat end faces.
The face width must leave a positive small end with room for the bore. Use these
parts for layout and interference review. A generated cutter, fillet, tooth contact
and loading analysis remain separate manufacturing decisions.

[std.gear_helical](../ops/std.gear_helical.md) uses the normal module and normal pressure
angle. Compare with the [KG technical reference](https://www.kggear.co.jp/en/wp-content/themes/bizvektor-global-edition/pdf/TechnicalData_KGSTOCKGEARS.pdf)
when converting between normal and transverse dimensions. Dividing the normal module
by the cosine of the helix angle gives the transverse module. Multiplying by the
tooth count gives the pitch diameter.

```sh
cadforai std.gear_helical module_mm=2 teeth=20 helix_deg=-20 width_mm=10 bore_mm=6 kernel=brep save_as=driven
cadforai io.write model=driven@v1 path=driven.step
cadforai io.read path=driven.step save_as=reopened
cadforai measure.summary model=reopened@v1
```

The example has pitch diameter 42.567 mm and twist −9.798°. The signed lead is
the axial distance for one complete turn. A straight tooth has no finite lead.
The B-rep sweeps the involute around a helical guide. The mesh joins sampled
sections. Both use a sharp root extension. Inspect `check.solid` warnings on the
actual export. Its thin-region test also samples triangles at slanted B-rep ends.
A watertight STEP result alone does not clear a tessellation warning.

## Timing belts, roller chains and worms

| Need | Operation and inputs | What to check |
|---|---|---|
| Belt pitch circle | `std.pulley profile=GT2 teeth=20 width_mm=6 bore_mm=5` | 2 mm pitch × 20 / π gives 12.732 mm. The land diameter is 12.224 mm. |
| Chain roller centres | `std.sprocket chain=08B teeth=20 bore_mm=10` | 12.7 mm / sin(π / 20) gives 81.184 mm. Check the roller seat and width between inner plates. |
| Worm reduction | `std.worm module_mm=2 starts=1 d_mm=20 wheel_teeth=30` | 6.283 mm lead, 5.711° lead angle and 30 to 1 reduction. This is a calculation with no geometry. |

[std.pulley](../ops/std.pulley.md) accepts 2GT (also GT2 and 2MR) and 3GT (also 3MR).
The [2GT dimensions](https://edpt.com.tw/big5/upfiles/shop/files/2GT2.pdf)
and [3GT dimensions](https://uk.misumi-ec.com/pdf/fa/2014/P1_1383-1384_F19_EN.pdf)
set the pitch, radial offset and groove depth. The smooth groove is an approximation
for space planning. Request the manufacturer's tooth drawing before making a production pulley.
Use `std.lookup table=timing_pulleys` to see the inputs.

[std.sprocket](../ops/std.sprocket.md) uses the chain pitch as a chord.
The `roller_chain_b` table covers simplex 06B, 08B, 10B, 12B and 16B
from the [Renold catalogue](https://www.renold.com/media/4092276/transmission-chain-catalogue-renold-uk.pdf)
and [British-series dimensions](https://rextonchain.com/products/roller-chains/).
The model joins a roller seat to tangent flank arcs and a circular tip land,
using the [chain drive geometry ranges](https://uomustansiriyah.edu.iq/media/lectures/5/5_2019_01_01%2102_50_38_PM.pdf#page=13).
The chosen face width defaults to 90% of the inner link width. Check side clearance,
runout and wear allowance for the real chain.

[std.worm](../ops/std.worm.md) multiplies the axial pitch by the number of starts.
Use the axial module of the worm. The speed ratio is wheel teeth divided by starts.
Efficiency, self-locking and load capacity require additional evidence.

## What the regression tests cover

The range tests build all 41 screw table entries as meshes and compare their measured
lengths, thread regions and nominal stress areas. They also build the 76 listed
size and pitch combinations and inspect the actual radii. Separate tests check the
motion of modelled rods inside cut bores, including deliberate phase errors, and
roll 18/36, 20/30 and 19/29 tooth gear pairs through five positions in a tooth cycle.
An independent STEP round trip checks the unloaded spring, screw, thread and gear
dimensions and volumes. These are digital checks. Physical assembly, load ratings,
tool access, wear and the process-specific allowance remain separate decisions.
