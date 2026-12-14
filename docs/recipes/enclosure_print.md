---
op: model.script
since: "1.0.0"
stability: stable
kernels: [mesh]
tier: P0
---

# Build, check and slice a parametric electronics enclosure

Create an open housing with a script, verify the expected volume, inspect the print and optionally invoke OrcaSlicer.

## Run the example

Start at the repository root with the [development environment](../quickstart.md) active.
In Bash or PowerShell, use a fresh working folder so that files and model revisions stay together.

```sh
mkdir demo-enclosure_print
cd demo-enclosure_print
python ../examples/enclosure_print/example.py
```

The [Python script](../../examples/enclosure_print/example.py) prints one JSON object. Inspect `data`
for measurements and verdicts and `files` for deliverables.

Run a related check directly from the same directory.

```sh
cadforai check.fdm model=housing
```

## What the script builds

Inspect the embedded Python source before executing it. `model.script` runs Python in a child process
with local file access. It can be disabled by workspace policy. The script declares a length parameter
using `P`, so the input string `2 mm` is converted before the geometry is built.

A 34 × 22 × 12 mm box loses a 30 × 18 × 10 mm pocket. The remaining 3,576 mm³ forms a 2 mm base
and four walls. The script checks the body with `measure.summary` and `check.fdm` and writes
`housing.stl`. Read `data.fdm_verdict` and `data.issues` before using that file.

## Run the optional slicer step

With OrcaSlicer installed, run the following in the demo folder.

```sh
cadforai slice.detect slicer=orca
python ../examples/enclosure_print/example.py --slice
```

A local OrcaSlicer 2.4.2 run produced 60 layers and an estimated 4.12 g of filament.
The estimates depend on profiles and version. Check `data.sliced` before reading `toolpath`,
`layers`, `filament_g` or `time_s`. This workflow does not contact a printer.
See [slicer profiles and checks](../domains/slicing.md).
