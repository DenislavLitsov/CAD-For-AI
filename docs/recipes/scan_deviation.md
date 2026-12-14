---
op: measure.deviation
since: "1.0.0"
stability: stable
kernels: [mesh, pointcloud]
tier: P0
---

# Compare an XYZ point cloud with a CAD model

Find a local high spot by measuring a partial scan against the reference surface in millimeters.

## Run the example

From a clone with the [development environment](../quickstart.md) active, start in the repository root.
These commands work in Bash and PowerShell. Use a fresh output folder for each run.

```sh
mkdir demo-scan_deviation
cd demo-scan_deviation
python ../examples/scan_deviation/example.py
```

The [Python example](../../examples/scan_deviation/example.py) prints one JSON object.
A shorter check you can run separately is

```sh
cadforai measure.deviation a=fixture:box b=fixture:box:x_mm=11 samples=4000
```

## Preserve the datum

The short command compares two boxes. The complete script creates a 20 × 20 × 10 mm box
centered at the origin and writes `scan.xyz` with 289 samples on its top face.
The nominal plane is z=5 mm. Most points stand 0.05 mm proud and the center patch stands
0.30 mm proud. `io.read` loads XYZ coordinates as a point cloud with explicit millimeter units.

Use the nominal model as `a` and the scan as `b` in `measure.deviation`.
The inputs already share a frame, so `align="none"` preserves the offset. Registration can
hide a dimensional error when a partial scan has no independent datum.

## Interpret the signed distances

The average is about +0.072 mm, but `b_to_a_max_mm` and `p95_mm` are 0.30 mm.
The observed surface misses the example's 0.20 mm limit. A partial scan tells you only about
the points measured. The reverse model-to-cloud distance can instead reflect missing coverage.

Inspect the returned `signed_map` NPZ path in `files`. With NumPy, select
`m["points_mm"][m["deviation_mm"] > 0.2]` from `m = np.load(path)` to isolate 25 high points.
