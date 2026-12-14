---
op: gcode.coverage
since: "1.0.0"
stability: stable
kernels: [mesh, toolpath]
tier: P0
---

# Check whether a load path prints solid and compare stiffness

Flag a sparse core, create a modifier zone and compare measured fill over the same straight section.

## Run the example

Start at the repository root with the [development environment](../quickstart.md) active.
In Bash or PowerShell, use a fresh working folder so that files and model revisions stay together.

```sh
mkdir demo-solid_neck
cd demo-solid_neck
python ../examples/solid_neck/example.py
```

The [Python script](../../examples/solid_neck/example.py) prints one JSON object. Inspect `data`
for measurements and verdicts and `files` for deliverables.

Run a related check directly from the same directory.

```sh
cadforai check.fdm model=fixture:neck
```

## Separate geometry, slicing and mechanics

`check.fdm` predicts about 0.597 filled fraction for the neck using two walls and 15% infill.
`model.intent` marks `neck.wall` as a solid zone. `print.zones` should return one modifier.

The script also compares two **synthetic cylindrical coupons**. A pair of toolpaths share a 5.6 mm
diameter and 10 mm height. One has a hollow core and the other solid infill. `fe.voxel_static` uses
0.4 mm voxels, PLA, a fixed base and a 10 N axial load. Read the two stiffness estimates in N/mm.
They describe this coupon only. A complete part needs its own material measurements, constraints,
model, toolpath and mesh convergence checks. See [finite elements](../domains/finite-elements.md).

## Measure actual slices

Install OrcaSlicer for the optional comparison. In the demo directory run

```sh
python ../examples/solid_neck/example.py --slice
```

Both runs disable automatic small-area infill and anchoring so the modifier is the main difference.
A second cylinder limits `gcode.coverage` to the straight neck, 6 mm tall from Z = 4 mm to 10 mm.
The zone itself reaches beyond this interval. In OrcaSlicer 2.4.2 both measurements covered
30 layers. The minimum filled fraction increased from about 0.641 to 0.987. Without the flag,
`data.slices` is null. A stock slicer preset can fill a small core without the modifier,
so always inspect the actual G-code. See [toolpath measurements](../domains/gcode-twin.md).
