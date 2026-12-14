---
op: io.read
since: "1.0.0"
stability: stable
kernels: [mesh, brep]
tier: P0
---

# Inspect a STEP or STL for dimensions, mass, holes and thin walls

Get a part's size and validity first, then estimate its mass and locate features worth investigating.

## Run the example

From a clone with the [development environment](../quickstart.md) active, start in the repository root.
These commands work in Bash and PowerShell. Use a fresh output folder for each run.

```sh
mkdir demo-inspect_step
cd demo-inspect_step
python ../examples/inspect_step/example.py
```

The [Python example](../../examples/inspect_step/example.py) prints one JSON object.
A shorter check you can run separately is

```sh
cadforai measure.features model=fixture:plate_holes
```

## Inspect your own file

Pass a workspace-relative path in the demo folder with an explicit density profile. STEP input requires
B-rep support. Confirm the STL's source units before interpreting any number.

```sh
python ../examples/inspect_step/example.py housing.step --material material:al6061
python ../examples/inspect_step/example.py prototype.stl --units mm --material material:pla
```

## Read the result

With no argument, the script exports a drilled plate as a bare STL and reads it back.
It checks `measure.bbox` and `check.solid` before asking for mass or thickness.
The default gives `data.size_mm` of [80, 20, 5] mm, four holes and about 20.545 g
assuming aluminum 6061 at 2.7 g/cm³. The wall scan reports a 5 mm sampled minimum.

On an invalid solid inspect `data.findings` before doing more work. A surface can have a meaningful
size without enclosing a volume. Treat reconstructed holes as candidates and `sampled_wall_min_mm`
as an estimate. Use `measure.thickness` on a smaller region for more detail.
The returned `data.model` pins the input revision for follow-up calls.
