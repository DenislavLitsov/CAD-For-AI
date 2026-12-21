---
op: check.molding
since: "1.0.0"
stability: stable
kernels: [brep]
tier: P0
---

# Review injection molding draft, side holes and walls in a STEP file

Compare mold opening directions to see which surfaces obstruct release and which still need draft.

Where the process has measured shrinkage data, supply `shrink_range_pct` and `size_tolerance_mm` to
compare the possible finished dimensions with the target. An existing tool can be checked with
`cavity_size_mm` in the same XYZ axes.

## Run the example

From a clone with the [development environment](../quickstart.md) active, start in the repository root.
These commands work in Bash and PowerShell. Use a fresh output folder for each run.

```sh
mkdir demo-molding_review
cd demo-molding_review
python ../examples/molding_review/example.py
```

The [Python example](../../examples/molding_review/example.py) prints one JSON object. It requires B-rep support.
A shorter check you can run separately is

```sh
cadforai check.molding model=fixture:side_hole_wall pull=+z min_draft_deg=1
```

## Interpret the undercut

The example uses `part.boolean` to subtract a 6 mm diameter transverse cylinder from a
25 × 3 × 20 mm wall. It writes `wall.step` and reviews the reimported part.
To analyze another STEP, replace the construction block with your own `io.read` call.

- Along +Z, the transverse bore produces `MOLD_UNDERCUT`. Its area is approximately
  π × 6 × 3 mm², or 56.55 mm². The wall is about 3 mm thick.
- Along +Y, the bore aligns with the pull and the detected undercut drops to 0 mm².
  The result still contains `MOLD_DRAFT` at the specified 1° minimum.

Report both verdicts. The second direction eliminates one problem while leaving other release
surfaces to redesign. Review the parting line and inspect local findings before changing geometry.
This geometric screen excludes flow, packing, shrinkage and cooling.
