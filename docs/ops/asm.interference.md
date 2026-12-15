# asm.interference

Check interference between assembly parts at a pose.

**Stable** · version 1.0.1

Accepted model kinds include asm.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `asm` | `AsmIn` | required | assembly of solid parts. |
| `pose` | `dict[str, float \| str]` | `{}` | free joint values, with omitted joints at home. |
| `pairs` | `all \| list[list[str]]` | `"all"` | all pairs or a list of part name pairs. |
| `search_mm` | `float mm >0` | `2.0` | initial gap search radius, extended automatically for more distant parts. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `min_gap_mm` | mm | scalar | least separation, zero at contact or overlap |
| `max_overlap_mm3` | mm3 | scalar | largest shared volume of two parts |
| `pairs` | table | table | a, b, min_gap_mm, overlap_mm3 |

## Interpretation

B-rep parts are tessellated. Touching parts have zero gap and zero overlap.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_MODEL_INVALID`, `E_PARAM_CONFLICT`, `E_UNIT_DIMENSION`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai asm.interference --json -` send just `params` on stdin.

```json
{
  "op": "asm.interference",
  "params": {
    "asm": "fixture:asm_hinge"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
  },
  "data": {
    "max_overlap_mm3": 0,
    "min_gap_mm": 0,
    "pairs": {
      "cols": [
        "a",
        "b",
        "min_gap_mm",
        "overlap_mm3"
      ],
      "rows": [
        [
          "base",
          "lid",
          0,
          0
        ]
      ]
    }
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "asm.interference@1.0.1",
  "summary": "1 pairs, min gap 0 mm, max overlap 0 mm3"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `min_gap_mm` | 0 | 1e-08 |
| `max_overlap_mm3` | 0 | 1e-08 |

## Verification

- [`tests/ops/asm/test_interference.py::test_pair_volume_and_distance`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_interference.py)
- [`tests/ops/asm/test_interference.py::test_containment_and_touch`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_interference.py)
- [`tests/ops/asm/test_interference.py::test_contact_roundoff_preserves_resolvable_clearances`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_interference.py)

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.interference --format json`
