---
op: check.sla
since: "1.0.0"
stability: stable
kernels: [mesh]
tier: P0
---

# Check SLA drain holes, resin traps and SLS powder escape

Compare the trapped volumes of a closed hollow sphere and the same part with a pair of openings.

Supply `required_openings` to enforce a count on every chamber. Set `opening_loss_mm` to the measured
loss in diameter. Compare `cavities_below_target` with `cavity_details` before changing a drain or
powder exit.

## Run the example

Start at the repository root with the [development environment](../quickstart.md) active.
In Bash or PowerShell, use a fresh working folder so that files and model revisions stay together.

```sh
mkdir demo-resin_prep
cd demo-resin_prep
python ../examples/resin_prep/example.py
```

The [Python script](../../examples/resin_prep/example.py) prints one JSON object. Inspect `data`
for measurements and verdicts and `files` for deliverables.

Run a related check directly from the same directory.

```sh
cadforai check.sla model=fixture:hollow_sphere
```

## Compare the revisions

The direct check is an intentional failure. The outer and inner radii are 10 mm and 8 mm. The sealed
void has a theoretical volume of about 2,145 mm³. `check.sla` and `check.sls` estimate trapped
material on voxels, so expect a small difference between the two numbers and the analytical volume.

The script uses `mesh.boolean` to cut a 6 mm diameter cylinder through both poles. It repeats
both checks on the returned version.

| Evidence | Closed shell | Vented shell |
| --- | ---: | ---: |
| SLA drain openings | 0 | 2 |
| SLS escape openings | 0 | 2 |
| Trapped resin and powder | About 2,140 mm³ each | 0 mm³ each |
| SLA islands | 0 | 0 |

## Review a real part

Use machine-specific printer profiles and the intended orientation. Inspect the individual verdicts and
the opening count. A cavity may be geometrically connected yet have a passage too small for the profile.
The checks screen geometry and do not simulate liquid flow, peel force or powder removal.
See [manufacturing checks](../domains/manufacturing-checks.md).
