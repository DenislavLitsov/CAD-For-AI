---
op: gen.bracket
since: "1.0.0"
stability: stable
kernels: [brep]
tier: P0
---

# Create a parametric bracket, export STEP and draw three orthographic views

Build a dimensioned L bracket once, then derive the exchange file, drawing and tool-access report from the same revision.

For a head or washer, pass its outside diameter as `seat_d_mm` to `gen.bracket`. The generator checks
the seating disk against the leg edges, fillets and gusset before drilling. Check access
independently.

## Run the example

From a clone with the [development environment](../quickstart.md) active, start in the repository root.
These commands work in Bash and PowerShell. Use a fresh output folder for each run.

```sh
mkdir demo-bracket_cnc
cd demo-bracket_cnc
python ../examples/bracket_cnc/example.py
```

The [Python example](../../examples/bracket_cnc/example.py) prints one JSON object. It requires B-rep support.
A shorter check you can run separately is

```sh
cadforai gen.bracket kind=L thickness_mm=3 leg_a_mm=30 leg_b_mm=40 width_mm=20 holes=M4 fillet_mm=2
```

## What to verify

1. `gen.bracket` makes a 3 mm thick bracket with 30 mm and 40 mm legs, 20 mm width,
   a 2 mm inside fillet and two M4 clearance holes. Edit the parameters in the script to vary it.
2. `draw.views` requests front, top and right projections with hidden lines. The front projection
   spans 30 × 40 mm. The top projection spans 30 × 20 mm. Read the actual dimensions in `data.views`.
3. `io.write` creates `bracket.step` and `bracket.dxf`. Keep the metadata files beside them to
   preserve labels. The DXF contains projected edges, with no GD&T or manufacturing dimensions.
4. `check.cnc` screens two setup directions using a 4 mm end mill. Read `cnc_verdict` and
   `inaccessible_area_mm2` even when `ok` is true. The sample reports 0 mm² inaccessible area.
   The check does not model fixturing or generate a toolpath.

Next, [inspect the STEP](inspect_step.md) to verify envelope and volume before handing it off.
