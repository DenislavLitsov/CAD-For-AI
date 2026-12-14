---
op: design.search
since: "1.0.0"
stability: stable
kernels: [mesh]
tier: P0
---

# Find the thinnest passing wall with a sweep and a search

Bracket a wall thickness requirement with three measurements, then use bisection to refine the passing value.

## Run the example

Start at the repository root with the [development environment](../quickstart.md) active.
In Bash or PowerShell, use a fresh working folder so that files and model revisions stay together.

```sh
mkdir demo-design_search
cd demo-design_search
python ../examples/design_search/example.py
```

The [Python script](../../examples/design_search/example.py) prints one JSON object. Inspect `data`
for measurements and verdicts and `files` for deliverables.

Run a related check directly from the same directory.

```sh
cadforai measure.thickness model=fixture:box:x_mm=20,y_mm=8,z_mm=0.8 samples=500
```

## Inspect the search

The pipeline creates a 20 × 8 mm coupon with variable thickness and measures it using 500 surface samples.
`design.sweep` runs the 0.4, 0.8 and 1.2 mm cases. Their volumes are 64, 128 and 192 mm³. For a table
returned by the toolkit, use the column names before reading a row. The sweep's verdict describes
pipeline execution. Its rows have no wall constraint yet.

`design.search` applies `wall.min_mm >= 0.8mm` with a tolerance of 0.001 mm. Expect
`data.best_mm` and `data.measured_mm` near 0.8 mm. The first is the input parameter,
the second is the minimum measured wall thickness. The distinction matters for tapered parts.

## Apply it to another part

Replace `coupon` with the geometry steps of your pipeline and retain the reference in the measurement
step. Recheck that the low and high inputs straddle a single transition. A nonmonotone response needs
a finer sweep before a boundary search. Sampling can miss small local defects, so run a denser check
on the selected revision. See [pipeline expressions](../domains/pipelines-and-intent.md).
