# Regression cases

Every confirmed finding of a review, and every artifact a past project ran into, becomes a case here before the fix
merges (ARCHITECTURE.md sections 7.8 and 8.15). `tests/regression/test_cases.py` runs every case on every CI run;
`tests/regression/test_appendix_a.py` checks that each case id named in appendix A exists.

## Files

- One file per finding: `R-<pkg>-<nnnn>.json`, numbered within the owning package (`R-core-0004`, `R-check-0002`,
  `R-pipe-0001`), so packages working in parallel never collide. A package adds new files only; cases are never
  deleted or renumbered.
- Variants of one finding share the file: their ids are `<file stem>-<variant>` (`R-core-0001-cw`).
- Format (the same as a workspace's `checks.cadforai.json`, schema `regression-1`):

```json
{"cadforai": 1,
 "cases": [{"id": "R-sketch-0002-kerf",
            "title": "kerf compensation of a 50 mm square with kerf 0.2 encloses a^2 + 2ak + pi k^2 / 4 = 2520.031 mm2",
            "op": "draw.kerf",
            "with": {"target": "fixture:flat_square", "kerf_mm": 0.2},
            "assert": ["within(area_mm2, 2520.0314, 0.001)", "contours_outer == 1"],
            "near_policy": "fail",
            "source": "where the finding came from, and the derivation of the expected values"}]}
```

## Writing a case

- `op` is any registered op name (or `op@1`); `with` holds its parameters as on the command line or in a pipeline
  step. Inputs come from fixtures (`fixture:box:x_mm=10`), files the case creates through its op, or inline values;
  never from files outside the repository.
- `assert` is a list of expressions of section 4.14 over the full-precision envelope: `ok`, `verdict`, `data`
  (also as bare metric names: `area_mm2`), `checks["<id>"].status`, `findings`, `models`, `files`, `summary`,
  `error` (`error.code`, `error.msg`, `error.fix` of an error envelope) and `warn` (the list of warning codes).
  `within(x, target, tol)`, unit literals (`0.35mm`) and `pi` work.
- Put the closed form of every expected value in `title` or `source`, with its derivation.
- `near_policy` defaults to `fail`: a value inside the op's accuracy band on the failing side still fails. Use
  `warn` only when the finding was about a different quantity.
- Cases of the core's fake ops (`x.coretest.*`) run inside `cad_for_ai.testing.case_context(case)`; the runner
  enters it around every case.

## Running

```
python -m pytest tests/regression                       # every case, plus the appendix A ids
python -m pytest tests/regression -k R-core-0004        # one case
```

A case whose op is not registered in the tree under test (its package has not landed) or needs a missing extra or
tool is skipped with the reason. In a workspace, `report.regress` writes a case and `check.regress` re-runs it.
