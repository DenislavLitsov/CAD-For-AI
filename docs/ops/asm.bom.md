# asm.bom

List each assembly part with its material, mass and specification.

**Stable** · version 1.0.0

Accepted model kinds include asm.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `asm` | `AsmIn` | required | assembly with named solid parts. |
| `material` | `ProfileRef \| None` | `null` | fallback for unassigned parts, using the configured material when omitted. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `rows` | table | table | part, qty, kind, mass_g, material and spec per instance |
| `total_mass_g` | g | scalar | sum of the part masses |

## Interpretation

Each named instance counts once, even when two instances use the same solid.
Masses come from measure.mass. The spec column is null for a part without a specification.

[Diagnostics](../errors.md) include `E_PARAM_MISSING`, `E_MODEL_INVALID`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai asm.bom --json -` send just `params` on stdin.

```json
{
  "op": "asm.bom",
  "params": {
    "asm": "fixture:asm_hinge"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-09
  },
  "data": {
    "rows": {
      "cols": [
        "part",
        "qty",
        "kind",
        "mass_g",
        "material",
        "spec"
      ],
      "rows": [
        [
          "base",
          1,
          "mesh",
          19.84,
          "material:pla",
          null
        ],
        [
          "lid",
          1,
          "mesh",
          8.128,
          "material:petg",
          null
        ]
      ]
    },
    "total_mass_g": 27.968
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "asm.bom@1.0.0",
  "summary": "2 parts, total mass 27.968 g"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `total_mass_g` | 27.968 | 1e-08 |

## Verification

- [`tests/ops/asm/test_bom.py::test_hinge_bom`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_bom.py)
- [`tests/ops/asm/test_bom.py::test_material_fallback_and_duplicate_instances`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_bom.py)

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.bom --format json`
