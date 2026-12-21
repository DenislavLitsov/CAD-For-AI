---
op: asm.sweep
since: "1.0.0"
stability: stable
kernels: [mesh, asm]
tier: P0
---

# Check a print-in-place hinge over 110 degrees of motion

Use the joint returned with the hinge to sweep two moving parts and replay the minimum-gap pose.

Check `first_contact_pose` for initial touch and `first_overlap_pose` for the first sampled
penetration. A moving pair can stay in contact without a measurable overlap. Review
`unresolved_intervals` before accepting the clearance.

## Run the example

Start at the repository root with the [development environment](../quickstart.md) active.
In Bash or PowerShell, use a fresh working folder so that files and model revisions stay together.

```sh
mkdir demo-pip_hinge
cd demo-pip_hinge
python ../examples/pip_hinge/example.py
```

The [Python script](../../examples/pip_hinge/example.py) prints one JSON object. Inspect `data`
for measurements and verdicts and `files` for deliverables.

Run a related check directly from the same directory.

```sh
cadforai fit.print_clearance joint=pip_radial
```

## Build the joint once

`print.pip_hinge` makes three 8 mm knuckles in A–B–A order. The axis is 4 mm above the bed.
`asm.create` takes the returned `add_a` and `add_b` models and joint definition. This isolates the
knuckles. To include real leaves, subtract each matching `cut_a` or `cut_b` volume from the leaf,
then union its matching positive volume before assembly.

## Use the measured gap

`asm.sweep` requests 0–110° with a minimum required gap of 0.30 mm. The reference mesh
starts with 0.35 mm radial and 0.45 mm face clearance. Across motion it reaches about 0.34847 mm.
Turning faceted surfaces can produce a slightly smaller value than the modeled starting gap.

The script calls `asm.interference` with the exact returned `at_pose`. Verify
`data.replay_gap_mm` against `data.min_gap_mm`. Several poses can share the same minimum.
A sweep samples and refines intervals. An `incomplete` verdict leaves an unresolved interval and
cannot justify a pass. Physical clearances also depend on printer calibration, bridging and finish.
See [assembly checks](../domains/assemblies-and-calculators.md).
