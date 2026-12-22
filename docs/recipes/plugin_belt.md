---
op: check.rules
since: "1.0.0"
stability: stable
kernels: [mesh]
tier: P0
---

# Add a belt calculator, implement an interface and test a rule pack

Extend a local workspace with two reviewed Python modules and a declarative mass check.

## Run the example

Start at the repository root with the [development environment](../quickstart.md) active.
In Bash or PowerShell, use a fresh working folder so that files and model revisions stay together.

```sh
mkdir demo-plugin_belt
cd demo-plugin_belt
python ../examples/plugin_belt/example.py
```

The [Python script](../../examples/plugin_belt/example.py) prints one JSON object. Inspect `data`
for measurements and verdicts and `files` for deliverables.

## Review the extensions

Python plugins execute local code. Review [belt.py](../../examples/plugin_belt/belt.py),
[drives.py](../../examples/plugin_belt/drives.py) and the [rule pack](../../examples/plugin_belt/drive.basic.json)
before running them. The example creates an isolated folder named `belt-demo-...` under the demo
directory. It copies only these three files and runs the contract kit on each.

The belt tool finds the pitch length of an uncrossed belt from tangent lengths and the two pulley arcs.
Pitch diameters of 20 and 40 mm with 100 mm center distance give about 295.249 mm.
The calculator rejects overlapping pitch circles and reversed input sizes.

## Try the installed operations

Change into the directory named by `data.workspace` first. The plugin loader uses the current workspace.

```sh
cadforai x.belt.length d_small_mm=20 d_large_mm=40 center_mm=100
cadforai x.drives.reduction module_mm=2 starts=1 d_mm=20 wheel_teeth=30
cadforai std.worm module_mm=2 starts=1 d_mm=20 wheel_teeth=30
cadforai check.rules model=fixture:cube pack=drive.basic
```

The example defines the interface `x.drives.reduction` and supplies its provider
`x.drives.worm`. It compares the 30-to-1 reduction with the built-in `std.worm`.
The 2π mm lead follows from the single start and axial module. The rule pack checks
a 2 g limit on a PLA control cube.

To start another implementation while the sample interface is installed, use
`cadforai plugin new x.alternative --implements x.drives.reduction --dir other`.
This generates the signature and acceptance tests. Keep providers separate or
select one explicitly before calling a shared interface.
See [writing plugins](../plugins/writing-plugins.md) and [reserved contracts](../plugins/interfaces.md).
