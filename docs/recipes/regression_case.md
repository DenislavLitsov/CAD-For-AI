---
op: report.regress
since: "1.0.0"
stability: stable
kernels: [mesh]
tier: P0
---

# Turn a wall-thickness finding into a permanent regression check

Save a review requirement against a named model and verify that the next revision corrects the failure.

## Run the example

Start at the repository root with the [development environment](../quickstart.md) active.
In Bash or PowerShell, use a fresh working folder so that files and model revisions stay together.

```sh
mkdir demo-regression_case
cd demo-regression_case
python ../examples/regression_case/example.py
```

The [Python script](../../examples/regression_case/example.py) prints one JSON object. Inspect `data`
for measurements and verdicts and `files` for deliverables.

Run a related check directly from the same directory.

```sh
cadforai check.regress file=coupon.cadforai.json
```

## Capture the failing observation

The first revision of `review_coupon` has a 0.6 mm wall. `measure.thickness` returns the minimum
and an envelope ID. `report.regress` takes that ID and the assertion `min_mm >= 0.8mm`, then writes
the rule to `coupon.cadforai.json`. The rule is useful even though it fails on the source revision.

## Replay against the right revision

`check.regress` first returns `fail`. A 1 mm wall replaces the named model and the same case now
returns `pass`. The script returns the case ID and both verdicts. The separate CLI command rechecks
all cases in the demo file.

Use a floating workspace name to track future revisions. A pinned reference such as
`review_coupon@v1` intentionally keeps targeting the original model. Preserve the editable pipeline
or script that creates that model alongside your regression file. See [design checks](../domains/pipelines-and-intent.md).
