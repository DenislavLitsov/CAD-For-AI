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
the rule to `coupon.cadforai.json`. It runs the new case once: `holds` is false here, because the source revision
fails. The rule is useful all the same.

## Replay against the right revision

`check.regress` first returns `fail`. A 1 mm wall replaces the named model and the same case now
returns `pass`. The script returns the case ID and both verdicts. The separate CLI command rechecks
all cases in the demo file.

The case follows the part. It stores the name `review_coupon`, also when you measured the reference
`review_coupon@v1` that every reply returns, and checks the newest revision. `guards` in the reply
names it. Pass `pinned=true` to keep targeting the revision you measured. A comparison such as
`measure.deviation a=review_coupon@v1 b=review_coupon` keeps the older revision by itself.

When a case cannot be judged, its status is `error` and the column `why` holds the reason, for
example a model that no longer exists. Repair the case then, not the part. The checks work on
copies and leave your models and files as they are. Preserve the editable pipeline
or script that creates that model alongside your regression file. See [design checks](../domains/pipelines-and-intent.md).
