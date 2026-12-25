# asm.mate

Align two part features once at home. Return a new assembly.

**Stable** · version 1.0.0

Accepted model kinds include asm.
Output model kind is `asm`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `asm` | `AsmIn` | required | assembly of solid parts. |
| `a` | `EntitySel` | required | part/face or asm::part/selector. |
| `b` | `EntitySel` | required | another part's plane, axis or vertex. |
| `kind` | `coincident\|concentric\|parallel\|distance\|angle` | required | coincident planes face each other. Concentric axes keep axial position. |
| `value_mm` | `float mm \| None` | `null` | distance only, along the fixed face's outward normal. |
| `value_deg` | `float deg \| None` | `null` | angle only, between normals (0..180) or axes (0..90). |
| `move` | `str \| None` | `null` | instance to reposition, default b's part. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the next version of asm) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `moved` | str | scalar | repositioned part |
| `residual_mm` | mm | scalar | linear mismatch after placement |
| `remaining_dof` | count | scalar | degrees of freedom left by this mate alone |

## Interpretation

Existing joints stay movable. No persistent constraint is added.

[Diagnostics](../errors.md) include `E_REF_SYNTAX`, `E_PARAM_RANGE`, `E_PARAM_MISSING`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_REF_NOT_FOUND`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai asm.mate --json -` send just `params` on stdin.

```json
{
  "op": "asm.mate",
  "params": {
    "a": "base/base.top",
    "asm": "fixture:asm_hinge",
    "b": "lid/lid.bottom",
    "kind": "distance",
    "value_mm": 2
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_deg": 1e-09,
    "abs_mm": 1e-09
  },
  "data": {
    "moved": "lid",
    "remaining_dof": 3,
    "residual_mm": 0
  },
  "method": "analytic",
  "models": {
    "out": "asm_hinge@v1"
  },
  "ok": true,
  "op": "asm.mate@1.0.0",
  "summary": "lid placed by distance mate, 3 freedoms left"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `residual_mm` | 0 | 1e-09 |
| `remaining_dof` | 3 | 0 |

## Verification

- [`tests/ops/asm/test_mate.py::test_distance_and_motion`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_mate.py)
- [`tests/ops/asm/test_mate.py::test_concentric`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_mate.py)

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.mate --format json`
