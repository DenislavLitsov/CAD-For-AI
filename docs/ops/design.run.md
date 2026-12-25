# design.run

Run a pipeline of op steps (assertions, foreach, matrix, baseline).

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `pipeline` | `str \| dict \| None` | `null` | a workspace file, or the pipeline. |
| `steps` | `dict \| None` | `null` | inline steps instead. |
| `vars` | `dict` | `{}` | var overrides (--set k=v). |
| `only` | `list[str] \| None` | `null` | these steps and their inputs. |
| `from_step` | `str \| None` | `null` | this step and what follows. |
| `baseline` | `str \| None` | `null` | last, none, a name or r:<id>. |
| `dry_run` | `bool` | `false` | plan only (cache status). |
| `workers` | `int \| None` | `null` | steps at once. |
| `save_baseline` | `str \| None` | `null` | store the run as this baseline. |

Choose at most one of `pipeline`, `steps`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `run` | ref | scalar | run id: .cadforai/runs/<fs id>/run.json |
| `steps` | table | table | per step: step status summary cached model |
| `failed` | table | list | failures: step with assert lhs rhs (lhs_<unit> rhs_<unit> for unit metrics), error msg fix, or verdict (inner: the failure in a recipe inside) |
| `vs_baseline` | table | table | largest changes vs the baseline run: path a b delta_pct |
| `baseline` | ref | scalar | the baseline run compared with |
| `outputs` | ref | map | the pipeline outputs, references resolved |

## Interpretation

Failed assertions fail their step; op errors skip the dependents. A limit may have a unit (l10_h >= 2000h).
Steps that change the same $step make variants of it under one name; W_VERSION_RACE says which one it means.
The verdict covers assertions and steps with a verdict of their own. A run without either has none.

[Diagnostics](../errors.md) include `E_PIPELINE_INVALID`, `E_PIPELINE_CYCLE`, `E_PARAM_RANGE`, `W_OUTPUT_UNRESOLVED`, `W_VERSION_RACE`.

## Example 1

Build a 10 mm cube and check its volume against 1000 mm3 inside the pipeline.

Pass this object to the MCP tool `cad_call`. For `cadforai design.run --json -` send just `params` on stdin.

```json
{
  "op": "design.run",
  "params": {
    "steps": {
      "c": {
        "assert": [
          "volume_mm3 == 1000"
        ],
        "op": "mesh.primitive",
        "with": {
          "shape": "box",
          "size_mm": [
            10,
            10,
            10
          ]
        }
      }
    }
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "checks": {
    "cols": [
      "id",
      "status",
      "value",
      "limit",
      "margin"
    ],
    "rows": [
      [
        "design.checks_passed",
        "pass",
        1,
        1,
        0
      ]
    ]
  },
  "data": {
    "steps": {
      "cols": [
        "step",
        "status",
        "summary",
        "cached"
      ],
      "rows": [
        [
          "c",
          "ok",
          "volume_mm3 1000, area_mm2 600, tris 12",
          false
        ]
      ]
    }
  },
  "files": {
    "run": ".cadforai/runs/r-<id>/run.json"
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "design.run@1.0.0",
  "summary": "PASS 1 steps: 1 ok",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `steps[0].status` | ok | 0 |

## Example 2

The 12 mm cube exceeds the volume limit. Expect ok=true and verdict=fail. The 10 mm baseline had a volume of 1000 mm³.

Start in a fresh temporary workspace. Run each setup call below with `cad_call` in order. Check `ok` and wait for any job to finish before continuing.

```json
{
  "op": "design.run",
  "params": {
    "pipeline": {
      "cadforai": 1,
      "name": "size_limit",
      "outputs": {
        "volume_mm3": "$size.data.volume_mm3"
      },
      "steps": {
        "size": {
          "assert": [
            "volume_mm3 <= 1200"
          ],
          "op": "measure.summary",
          "with": {
            "model": "fixture:cube"
          }
        }
      }
    },
    "save_baseline": "nominal",
    "workers": 1
  }
}
```

Pass this object to the MCP tool `cad_call`. For `cadforai design.run --json -` send just `params` on stdin.

```json
{
  "op": "design.run",
  "params": {
    "baseline": "nominal",
    "pipeline": {
      "cadforai": 1,
      "name": "size_limit",
      "outputs": {
        "volume_mm3": "$size.data.volume_mm3"
      },
      "steps": {
        "size": {
          "assert": [
            "volume_mm3 <= 1200"
          ],
          "op": "measure.summary",
          "with": {
            "model": "fixture:cube:size_mm=12"
          }
        }
      }
    },
    "workers": 1
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `outputs.volume_mm3` | 1728.0 | 1e-06 |
| `failed[0].rhs_mm3` | 1200.0 | 1e-06 |
| `vs_baseline[0].delta_pct` | 72.8 | 1e-06 |

## Verification

- [`tests/ops/design/test_run.py::test_var_typo`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_run.py)
- [`tests/ops/design/test_run.py::test_step_warnings`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_run.py)
- [`tests/ops/design/test_run.py::test_candidates`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_run.py)
- [`tests/ops/design/test_run.py::test_outputs_and_null_verdict`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_run.py)
- [`tests/ops/design/test_run.py::test_dag_from_refs_needs_and_expression_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_run.py)
- [`tests/ops/design/test_run.py::test_three_seeded_errors_one_envelope`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_run.py)
- [`tests/ops/design/test_run.py::test_failed_step_skips_only_dependents`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_run.py)
- [`tests/ops/design/test_run.py::test_foreach_list_in_index_order`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_run.py)
- [`tests/ops/design/test_run.py::test_matrix_33_steps_and_saves`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_run.py)
- [`tests/ops/design/test_run.py::test_baseline_last_compares_second_with_first`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_run.py)
- [`tests/ops/design/test_run.py::test_second_identical_run_all_cache_hits`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_run.py)
- [`tests/ops/design/test_run.py::test_unit_literal_assertion_and_dry_run`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/design/test_run.py)

[Related operations](../capabilities.md#design) · [Agent guide](../agent-guide.md) · `cadforai describe design.run --format json`
