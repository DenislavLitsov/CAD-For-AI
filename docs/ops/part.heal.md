# part.heal

Sew loose faces into closed solids and fix B-rep defects (ShapeFix) within a tolerance.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the B-rep (solids, shells or loose faces, as imported). |
| `tol_mm` | `float mm >0` | `0.001` | sewing and fixing tolerance: gaps up to this are closed. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `fixed_faces` | count | scalar | faces ShapeFix rebuilt or removed |
| `fixed_edges` | count | scalar | edges ShapeFix rebuilt or removed |
| `sewn` | count | scalar | free edges closed by sewing |
| `valid` | bool | scalar | the result is a valid closed solid |

## Interpretation

Closed shells become solids. valid: BrepModel.check() finds no failure (BRepCheck_Analyzer and
self-intersections), with a solid, no free edges and a positive volume; else the check solid.valid fails.
Faces keep their names (after sewing: by fingerprint).

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.heal --json -` send just `params` on stdin.

```json
{
  "op": "part.heal",
  "params": {
    "model": "fixture:box:kernel=brep"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.001
  },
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
        "solid.valid",
        "pass",
        true,
        true,
        null
      ]
    ]
  },
  "data": {
    "fixed_edges": 0,
    "fixed_faces": 0,
    "sewn": 0,
    "valid": true
  },
  "method": "exact_brep",
  "models": {
    "out": "box@v1"
  },
  "ok": true,
  "op": "part.heal@1.0.0",
  "summary": "PASS solid.valid True",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `sewn` | 0.0 | 0.0 |

## Verification

- [`tests/ops/part/test_heal.py::test_loose_box_faces_are_sewn_into_a_valid_solid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_heal.py)
- [`tests/ops/part/test_heal.py::test_an_open_face_stays_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_heal.py)
- [`tests/ops/part/test_heal.py::test_a_valid_solid_is_left_alone`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_heal.py)
- [`tests/ops/part/test_heal.py::test_self_intersecting_solids_are_not_valid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_heal.py)
- [`tests/ops/part/test_heal.py::test_a_closed_shell_becomes_a_solid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_heal.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.heal --format json`
