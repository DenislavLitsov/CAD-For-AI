---
op: asm.sweep
since: "1.0.0"
stability: stable
kernels: [brep, mesh, asm]
tier: P1
---

# Check a coupled gear pair for interference through motion

Mate a pinion and wheel to a base, drive one joint, then replay the minimum-gap pose.

When short contact matters, set `max_relative_step_mm` on the sweep. Inspect `unresolved_intervals`
and replay `first_overlap_pose` separately from first contact. The two can differ on a part that
starts against a guide.

## Run the example

From a clone with the [development environment](../quickstart.md) active, start in the repository root.
These commands work in Bash and PowerShell. Use a fresh output folder for each run.

```sh
mkdir demo-gearbox_motion
cd demo-gearbox_motion
python ../examples/gearbox_motion/example.py
```

The [Python example](../../examples/gearbox_motion/example.py) prints one JSON object. It requires B-rep support.
A shorter check you can run separately is

```sh
cadforai calc.gear_pair module_mm=1 teeth_1=18 teeth_2=36 width_mm=4
```

## Set up the assembly

The script derives a 27 mm center distance from `calc.gear_pair` for 18 and 36 teeth with 1 mm
module. `std.gear` makes the two gears with 0.15 mm pitch-circle thinning per gear.
`model.convert` creates preview meshes with 0.02 mm chord tolerance. The wheel starts half a tooth
pitch out of phase at +5°. Both axes point along +Z.

`asm.create` uses the calculator's signed `coupling_ratio` of −18/36. `asm.mate` places the bottom face
of each gear 1 mm above the base. These mates set the home placements. They do not constrain
the subsequent joint rotations.

## Verify the result

- `asm.sweep` samples the pinion from 0° to 20°, one repeating tooth pitch, and checks just the
  pinion and wheel against a 0.05 mm required gap. The end rotation is 20° for the pinion and
  −5° for the wheel, including its initial phase.
- Expect a sampled minimum near 0.141 mm and zero overlap. The quick screen uses `refine=False`.
  The example names the sweep's `accuracy.abs_mm` field `uncertainty_mm`. Report this absolute
  uncertainty with `verdict`. A warning means the tolerance band matters.
- Check `min_gap_lower_mm` against the requested clearance and read `unresolved_intervals`
  and `max_step_deg`. Follow the [interval guide](../domains/assemblies-and-calculators.md#recheck-an-unresolved-interval)
  when the samples cannot rule out a violation.
- The script passes `at_pose` unchanged to `asm.interference` and compares `replayed_gap_mm`.
  Only the free joint appears in `at_pose`. For more precision enable refinement and reduce
  tessellation tolerance.

To show the worst pose to a person, use **Checks → Show this pose**. If the sweep has no
lettered finding, send `viewer.focus` the assembly's pinned reference and the returned
`at_pose`. With Python, keep the envelope returned by `call`. Its `models["out"]` is the
reference string, while `unwrap().models["out"]` can be a model object.

This is a kinematic clearance test. The ideal flanks omit cutter fillets, wear and loading.
The ratio comes from a coupling, independent of contact.
