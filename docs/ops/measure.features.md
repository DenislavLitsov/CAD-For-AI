# measure.features

Recognise holes, fillets, chamfers, pockets, bosses, ribs and slots with their sizes.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid (B-rep: exact faces and edges; mesh: label groups and their primitive fits). |
| `kinds` | `list[str] \| str` | `"all"` | all, or kinds (holes fillets chamfers pockets bosses ribs slots): a list or "holes,fillets". |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `holes` | table | table | ref d_mm depth_mm through cbore [d, depth] csk [d, angle] thread_match |
| `fillets` | table | table | ref r_mm convex |
| `chamfers` | table | table | ref angle_deg width_mm (the setback on the larger face) |
| `pockets` | table | table | refs (floor, walls) depth_mm min_width_mm |
| `bosses` | table | table | ref d_mm h_mm (beta) |
| `ribs` | table | table | ref thickness_mm height_mm length_mm (beta) |
| `slots` | table | table | ref width_mm length_mm (beta) |
| `counts` | count | map | features found per kind |

## Interpretation

Holes: full concave cylinders, coaxial counterbores and countersinks; thread_match: the ISO 261 coarse
thread M1.6-M36 whose tap drill (d - pitch) is d. Fillets: partial cylinders or tori tangent to two faces.
Chamfers: planar bevels of straight edges; width_mm is the setback (part.chamfer's distance_mm). Pockets:
planar floors with concave walls. Bosses, ribs, slots and the mesh path are beta.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_PARAM_RANGE`.

## Example 1

a 80 x 20 x 5 plate with four d5 through holes

Pass this object to the MCP tool `cad_call`. For `cadforai measure.features --json -` send just `params` on stdin.

```json
{
  "op": "measure.features",
  "params": {
    "model": "fixture:plate_holes"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_deg": 2,
    "abs_mm": 0.002
  },
  "data": {
    "bosses": {
      "cols": [
        "ref",
        "d_mm",
        "h_mm"
      ],
      "rows": []
    },
    "chamfers": {
      "cols": [
        "ref",
        "angle_deg",
        "width_mm"
      ],
      "rows": []
    },
    "counts": {
      "bosses": 0,
      "chamfers": 0,
      "fillets": 0,
      "holes": 4,
      "pockets": 0,
      "ribs": 0,
      "slots": 0
    },
    "fillets": {
      "cols": [
        "ref",
        "r_mm",
        "convex"
      ],
      "rows": []
    },
    "holes": {
      "cols": [
        "ref",
        "d_mm",
        "depth_mm",
        "through",
        "cbore",
        "csk",
        "thread_match"
      ],
      "rows": [
        [
          "hole.wall[0]",
          5,
          5,
          true,
          null,
          null,
          "M6"
        ],
        [
          "hole.wall[1]",
          5,
          5,
          true,
          null,
          null,
          "M6"
        ],
        [
          "hole.wall[2]",
          5,
          5,
          true,
          null,
          null,
          "M6"
        ],
        [
          "hole.wall[3]",
          5,
          5,
          true,
          null,
          null,
          "M6"
        ]
      ]
    },
    "pockets": {
      "cols": [
        "refs",
        "depth_mm",
        "min_width_mm"
      ],
      "rows": []
    },
    "ribs": {
      "cols": [
        "ref",
        "thickness_mm",
        "height_mm",
        "length_mm"
      ],
      "rows": []
    },
    "slots": {
      "cols": [
        "ref",
        "width_mm",
        "length_mm"
      ],
      "rows": []
    }
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.features@1.0.0",
  "summary": "4 holes, 0 fillets, 0 chamfers, 0 pockets, 0 bosses, 0 ribs, 0 slots"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `counts.holes` | 4 | 0 |
| `holes[0].d_mm` | 5.0 | 1e-09 |
| `holes[0].depth_mm` | 5.0 | 1e-09 |

## Verification

- [`tests/ops/measure/test_features.py::test_plate_four_holes_mesh`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_features.py)
- [`tests/ops/measure/test_features.py::test_plate_four_holes_brep`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_features.py)
- [`tests/ops/measure/test_features.py::test_block_counts_and_sizes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_features.py)
- [`tests/ops/measure/test_features.py::test_blind_hole_countersink_and_chamfer`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_features.py)
- [`tests/ops/measure/test_features.py::test_kinds_limits_the_tables`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_features.py)
- [`tests/ops/measure/test_features.py::test_closed_void_is_no_pocket`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_features.py)
- [`tests/ops/measure/test_features.py::test_prism_sides_are_no_chamfers`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_features.py)
- [`tests/ops/measure/test_features.py::test_filleted_pocket_and_rounded_hole_rim`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_features.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.features --format json`
