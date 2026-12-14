---
op: draw.kerf
since: "1.0.0"
stability: stable
kernels: [flat]
tier: P0
---

# Lay out a laser-cut box and compensate the kerf

Generate six rectangular panels for an 80 × 60 × 44 mm plywood box with glued butt joints.

## Run the example

From a clone with the [development environment](../quickstart.md) active, start in the repository root.
These commands work in Bash and PowerShell. Use a fresh output folder for each run.

```sh
mkdir demo-laser_box
cd demo-laser_box
python ../examples/laser_box/example.py
```

The [Python example](../../examples/laser_box/example.py) prints one JSON object.
A shorter check you can run separately is

```sh
cadforai check.laser target=fixture:flat_square cut2d=cut2d:co2_60w_plywood_3mm
```

## From outside dimensions to paths

1. The top and base are 80 × 60 mm. With 3 mm stock, front and back are 80 × 38 mm.
   The two sides fit between them at 54 × 38 mm. The script lays out each pair with a 5 mm gap.
2. `io.read` imports the generated SVG into the CUT layer. `check.laser` checks the nominal
   outlines using `cut2d:co2_60w_plywood_3mm`. Six closed contours total 1,400 mm of perimeter.
3. `draw.kerf` moves each outline outward by half the profile kerf, here 0.1 mm.
   The offset curves enclose about 140.19 mm² more area in total.
4. `io.write` exports `box_paths.dxf`. This file already contains offset paths. Avoid a second
   compensation in the CAM software.

The stock profile is illustrative. Measure the kerf on a scrap of the same sheet first.
A change in stock thickness affects the panel dimensions as well as the selected profile.
