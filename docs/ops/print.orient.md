# print.orient

Rank print orientations: overhang, support volume, height, bed contact and islands.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part (a B-rep is tessellated). |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | printer profile (layer heights, overhang_deg). |
| `candidates` | `auto\|faces` | `"auto"` | auto = the 6 axis directions down plus the largest planar faces down; faces = planar faces only. |
| `top_k` | `int` | `3` | rows returned. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `rows` | table | table | orientations, best first: rotation_deg overhang_mm2 support_est_mm3 height_mm bed_contact_mm2 islands |

## Interpretation

Exact layer sections at the printer's mid-layer heights. overhang_mm2 is the area steeper than overhang_deg
(a 45 deg chamfer raises nothing); support_est_mm3 sums each steep region's area x its height above the
material or bed below it. Rank: least support, then overhang, islands, height, largest bed contact.
rotation_deg is model.transform's rotate_deg; print.place then puts the turned part on the bed.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

a round block on a 45 deg chamfer: the chamfer moves exactly one layer height per layer, no overhang

Pass this object to the MCP tool `cad_call`. For `cadforai print.orient --json -` send just `params` on stdin.

```json
{
  "op": "print.orient",
  "params": {
    "model": "fixture:chamfer_block:segments=32",
    "top_k": 2
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.2
  },
  "data": {
    "rows": {
      "cols": [
        "rotation_deg",
        "overhang_mm2",
        "support_est_mm3",
        "height_mm",
        "bed_contact_mm2",
        "islands"
      ],
      "rows": [
        [
          [
            180,
            0,
            0
          ],
          0,
          0,
          15,
          312.145,
          0
        ],
        [
          [
            0,
            0,
            0
          ],
          0,
          0,
          15,
          78.067,
          0
        ]
      ]
    }
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "print.orient@1.0.0",
  "summary": "best rotate_deg [180, 0, 0]: overhang 0.0 mm2, support 0.0 mm3, height 15.0 mm (10 orientations)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `rows[0].overhang_mm2` | 0.0 | 1e-06 |
| `rows[0].support_est_mm3` | 0.0 | 1e-06 |

## Verification

- [`tests/ops/print/test_orient.py::test_chamfered_cube_has_no_overhang`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_orient.py)
- [`tests/ops/print/test_orient.py::test_t_bar_lies_flat`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_orient.py)
- [`tests/ops/print/test_orient.py::test_support_estimate_of_a_ledge`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_orient.py)
- [`tests/ops/print/test_orient.py::test_faces_candidates_and_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_orient.py)
- [`tests/ops/print/test_orient.py::test_face_down_rotation_is_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_orient.py)

[Related operations](../capabilities.md#print) · [Agent guide](../agent-guide.md) · `cadforai describe print.orient --format json`
