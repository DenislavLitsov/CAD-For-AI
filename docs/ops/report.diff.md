# report.diff

Compare two stored results: changed metrics with deltas, verdict and check statuses.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `a` | `ResultRef` | required | the earlier result (r:<id>, or r:<id>.data.<key> for a part of it). |
| `b` | `ResultRef` | required | the later result. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `changed` | table | table | changed leaves: path a b delta delta_pct (largest change first) |
| `unchanged` | count | scalar | leaves that are equal |
| `n_changed` | count | scalar | changed leaves |

## Interpretation

Every leaf of data (nested keys, list items, table rows by their first cell, <cell>[k] for the k-th row
of a repeated first cell), the verdict and each check's status and value are compared; delta_pct =
(b - a) / |a| x 100. The 20 largest changes are listed; all of them are in files.changes.

[Diagnostics](../errors.md) include `E_REF_NOT_FOUND`.

## Example 1

Use the two setup result IDs. Volume changes from 1,000 to 6,000 mm3.

Start in a fresh temporary workspace. Run each setup call below with `cad_call` in order. Check `ok` and wait for any job to finish before continuing.

```json
{
  "op": "measure.summary",
  "params": {
    "model": "fixture:cube"
  }
}
```

```json
{
  "op": "measure.summary",
  "params": {
    "model": "fixture:box"
  }
}
```

Replace the example value for `a` with the `id` returned by setup call 1.

Replace the example value for `b` with the `id` returned by setup call 2.

Pass this object to the MCP tool `cad_call`. For `cadforai report.diff --json -` send just `params` on stdin.

```json
{
  "op": "report.diff",
  "params": {
    "a": "r:1a2b3c4d",
    "b": "r:5e6f7a8b"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "changed": {
      "cols": [
        "path",
        "a",
        "b",
        "delta",
        "delta_pct"
      ],
      "rows": [
        [
          "data.volume_mm3",
          1000,
          6000,
          5000,
          500
        ],
        [
          "data.area_mm2",
          600,
          2200,
          1600,
          266.67
        ],
        [
          "data.bbox_max_mm[2]",
          10,
          30,
          20,
          200
        ],
        [
          "data.size_mm[2]",
          10,
          30,
          20,
          200
        ],
        [
          "data.bbox_max_mm[1]",
          5,
          10,
          5,
          100
        ],
        [
          "data.bbox_min_mm[1]",
          -5,
          -10,
          -5,
          -100
        ],
        [
          "data.size_mm[1]",
          10,
          20,
          10,
          100
        ]
      ]
    },
    "n_changed": 7,
    "unchanged": 14
  },
  "method": "analytic",
  "ok": true,
  "op": "report.diff@1.0.0",
  "summary": "7 changed, 14 unchanged; largest data.volume_mm3 1000.0 -> 6000.0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `n_changed` | 7 | 0 |

## Verification

- [`tests/ops/report/test_diff.py::test_numeric_and_status_changes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/report/test_diff.py)
- [`tests/ops/report/test_diff.py::test_identical_results`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/report/test_diff.py)
- [`tests/ops/report/test_diff.py::test_subpath_and_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/report/test_diff.py)
- [`tests/ops/report/test_diff.py::test_table_rows_with_repeated_first_cells`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/report/test_diff.py)

[Related operations](../capabilities.md#report) · [Agent guide](../agent-guide.md) · `cadforai describe report.diff --format json`
