# Standard parts and fits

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

`std.thread` creates a right-handed solid on the Z axis, starting at z=0. The first call makes a threaded
rod. The second makes a cutter for an internal fine thread. Subtract it from a part to form the threaded bore.
For a cosmetic thread on an existing hole or boss, use `part.thread`.

Omit the pitch for the coarse series. The included table covers selected sizes and pitches from
[ISO 261:1998](https://cdn.standards.iteh.ai/samples/4165/ec50482690954e82931c52fdce3bc8bb/ISO-261-1998.pdf).
The returned `d_mm`, `d2_mm`, `d1_mm` and `d3_mm` are the basic major, pitch, internal minor and external
minor diameters from [ISO 724:2023](https://cdn.standards.iteh.ai/samples/85104/9815392ad8904c9aa23cf7727e7b1dde/ISO-724-2023.pdf).
`allowance_mm` moves the surface radially. A 0.1 mm allowance reduces a rod's diameter by 0.2 mm or enlarges
a bore by 0.2 mm. The reported basic diameters stay unchanged.

This operation is in beta. The default mesh approximates a twisted section at the configured tessellation
tolerance. The B-rep version sweeps a spline profile with a helical guide and supports up to 128 turns.
Both have flat ends without chamfers or thread runout.
