---
op: gcode.compare
since: "1.0.0"
stability: stable
kernels: [toolpath]
tier: P0
---

# Compare two slices for travel, print time, seams and solid fill

Detect missing solid infill in a changed toolpath even when its recorded print-time estimate stays the same.

## Run the example

Start at the repository root with the [development environment](../quickstart.md) active.
In Bash or PowerShell, use a fresh working folder so that files and model revisions stay together.

```sh
mkdir demo-compare_slices
cd demo-compare_slices
python ../examples/compare_slices/example.py
```

The [Python script](../../examples/compare_slices/example.py) prints one JSON object. Inspect `data`
for measurements and verdicts and `files` for deliverables.

Run a related check directly from the same directory.

```sh
cadforai gcode.compare a=fixture:gcode_box b=fixture:gcode_box
```

## Reproduce the change

The example uses the repository's [recorded OrcaSlicer output](../../tests/data/slicers/orca242_comb.gcode)
and a [controlled dropout variant](../../tests/data/slicers/orca242_comb_dropout.gcode).
It reads each through `gcode.read`, compares the two revisions and checks the travel delta
against separate `gcode.stats` calls. The standalone command compares identical fixtures as a control.

| Result | Expected |
| --- | ---: |
| Compared layers | 30 |
| Travel increase | 0.148032 m |
| Time in each file | 598 s |
| Moved seams | 0 |
| Layers short of solid infill | 2 |

The failing comparison is the expected result. The second file omits extrusion on selected paths.
Its unchanged time header does not prove that the slices are equivalent.

## Adapt to your files

Pass the earlier toolpath as `a` and the candidate as `b`. Signed deltas are candidate minus earlier.
Use the same placement or preserve plate transforms so a relocation cannot masquerade as
a seam change. Check `findings` and the per-layer report before accepting the revision.
See [G-code comparison](../domains/gcode-twin.md).
