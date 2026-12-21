---
op: std.screw
since: "1.0.0"
stability: stable
kernels: [mesh]
tier: P1
---

# Select metric screws, washers, nuts, bearings and gears

Check the length of a bolted stack and derive a gear bore from a bearing's nominal shaft size.

Pass `grip_mm` and, for a blind stop, `tap_depth_mm` to `std.screw`. Check `engagement_mm`,
`shoulder_clearance_mm` and `bottom_clearance_mm` against the intended stack. Use `min_rim_mm` to
check material between a gear bore and its roots.

## Run the example

From a clone with the [development environment](../quickstart.md) active, start in the repository root.
These commands work in Bash and PowerShell. Use a fresh output folder for each run.

```sh
mkdir demo-std_parts
cd demo-std_parts
python ../examples/std_parts/example.py
```

The [Python example](../../examples/std_parts/example.py) prints one JSON object.
A shorter check you can run separately is

```sh
cadforai std.lookup table=ISO4762 key=M4
```

## Check the stack

The script models an M4 socket-head screw with a 16 mm under-head length, an 8 mm plate,
a single 0.8 mm washer below the nut and a 3.2 mm regular nut. `std.hole_spec` gives a
4.5 mm medium clearance hole. The screw projects 4 mm beyond the nut, about 5.7 pitches.
A 3 mm hex key fits the screw, while the nut is 7 mm across flats.

Use the actual product drawing when assessing engagement and runout. The nominal projection
does not determine thread strength or tool access.

## Size the gear

`std.bearing` returns an 8 mm bore for designation 608. The example reuses this dimension as
the nominal shaft hole in a 20-tooth gear of module 1 mm. Its 17.5 mm root diameter leaves
a 4.75 mm radial rim before any keyway. `io.write` exports `gear.stl` in millimeters.

Match the bearing, shaft and bore using actual tolerances before manufacturing. For more
choices and the source of each dimension see [standard parts](../domains/standard-parts-and-fits.md).
