# part.loft

Loft a solid through one closed profile per sketch, in the order given.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `profiles` | `list[SketchIn]` | required | two or more sketches, one closed outline each (equal hole counts loft their holes too). |
| `ruled` | `bool` | `false` | straight (ruled) faces between neighbouring sections instead of smooth ones. |
| `model` | `BrepIn \| None` | `null` | the body to add to (op=union) or cut from (op=cut). |
| `op` | `new\|union\|cut` | `"new"` | new (just the loft), union or cut with model. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the resulting solid |

## Interpretation

Roles start (first section), end (last section) and side[k], k = the edge index in the first profile.

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_PARAM_RANGE`, `W_PART_NO_EFFECT`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.loft --json -` send just `params` on stdin.

```json
{
  "op": "part.loft",
  "params": {
    "profiles": [
      "fixture:part_rect:w_mm=20,h_mm=20",
      "fixture:part_rect:w_mm=10,h_mm=10,z_mm=10"
    ],
    "ruled": true
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-06
  },
  "data": {
    "volume_mm3": 2333.33
  },
  "method": "exact_brep",
  "models": {
    "out": "loft1@v1"
  },
  "ok": true,
  "op": "part.loft@1.0.0",
  "summary": "volume_mm3 2333.33"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 2333.333333 | 0.001 |

## Verification

- [`tests/ops/part/test_loft.py::test_ruled_square_frustum`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_loft.py)
- [`tests/ops/part/test_loft.py::test_equal_sections_give_a_prism`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_loft.py)
- [`tests/ops/part/test_loft.py::test_one_profile_is_rejected`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_loft.py)
- [`tests/ops/part/test_loft.py::test_sections_in_one_plane_have_no_volume`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_loft.py)
- [`tests/ops/part/test_loft.py::test_holed_sections_keep_start_end_and_bore_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_loft.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.loft --format json`
