---
op: fit.stackup
since: "1.0.0"
stability: stable
kernels: [mesh]
tier: P1
---

# Calculate tolerance stack-up from named dimension intents

Read the bore and outside diameter from a stored tube and compare worst-case, RSS and Monte Carlo wall thickness.

## Run the example

From a clone with the [development environment](../quickstart.md) active, start in the repository root.
These commands work in Bash and PowerShell. Use a fresh output folder for each run.

```sh
mkdir demo-stackup
cd demo-stackup
python ../examples/stackup/example.py
```

The [Python example](../../examples/stackup/example.py) prints one JSON object.
A shorter check you can run separately is

```sh
cadforai measure.features model=fixture:tube
```

## Measure before combining

On a tube with 20 mm outside diameter and 16 mm bore, `model.intent` attaches a dimension
to each cylindrical face. Each edit produces a new revision. The second call uses the first
revision, then `fit.stackup` remeasures the final one. The bore has `dir=-1` so it is subtracted.
Both plus and minus tolerances are positive magnitudes.

The tolerance on the outside diameter is ±0.10 mm and on the bore ±0.20 mm.
Each reported wall limit is half the corresponding diameter difference.

| Method | Minimum | Maximum |
| --- | ---: | ---: |
| Worst case | 1.850 mm | 2.150 mm |
| Root sum of squares | 1.888 mm | 2.112 mm |
| Monte Carlo, seed 0 | about 1.887 mm | about 2.112 mm |

The nominal wall is 2 mm. Under the independent normal defaults, the bore drives 80% of
the variance, so review that tolerance first. RSS and simulated bounds are statistical.
Only worst case combines the tolerance extremes. If the bore is eccentric, add the positional
error or inspect the geometry with `measure.thickness` before relying on this wall estimate.
