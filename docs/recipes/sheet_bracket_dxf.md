---
op: sheet.unfold
since: "1.0.0"
stability: stable
kernels: [brep, flat]
tier: P0
---

# Unfold a sheet-metal bracket to a DXF flat pattern

Set the inside radius and K-factor explicitly, then check bend geometry before exporting the blank.

## Run the example

From a clone with the [development environment](../quickstart.md) active, start in the repository root.
These commands work in Bash and PowerShell. Use a fresh output folder for each run.

```sh
mkdir demo-sheet_bracket_dxf
cd demo-sheet_bracket_dxf
python ../examples/sheet_bracket_dxf/example.py
```

The [Python example](../../examples/sheet_bracket_dxf/example.py) prints one JSON object. It requires B-rep support.
A shorter check you can run separately is

```sh
cadforai sheet.unfold model=fixture:part_sheet_l
```

## Follow the bend

`sheet.base` creates the reference sheet from a 20 × 10 mm rectangle with a 2 mm thickness,
a 2 mm inside bend radius and a K-factor of 0.5. `sheet.flange` adds a 30 mm leg at 90° to
`base.edge[e]`. The `material_outside` convention keeps the outside leg dimensions fixed.

The example checks the formed part with `check.sheet` and unfolds it with `sheet.unfold`.
One bend develops to π/2 × (2 + 0.5 × 2) mm, about 4.712 mm. The two outside setbacks
each consume 4 mm. The blank measures 10 × 46.712 mm, with area about 467.124 mm².

The output `blank.dxf` has cutting and bend geometry. Keep bend marks separate from the cut
path in the downstream tool. Confirm the K-factor and bend radius for the actual stock and die.
When starting from a plain solid, use `sheet.from_solid` to recover a reference sheet first.
