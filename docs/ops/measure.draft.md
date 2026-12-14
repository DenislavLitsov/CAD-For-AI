# measure.draft

Draft angle of every face against a pull direction, with area buckets.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid (B-rep normals exact; mesh faces from primitive fits). |
| `pull` | `Dir3` | `"+z"` | the pull (ejection) direction, a unit vector or +x -x +y -y +z -z. |
| `min_draft_deg` | `float deg` | `1.0` | the draft required; faces with \|draft\| below it count in area_below_mm2. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `min_draft_deg` | deg | scalar | smallest \|draft\| over the surface (0 for a wall parallel to pull) |
| `area_below_mm2` | mm2 | scalar | area whose \|draft\| is below the required min_draft_deg |
| `negative_area_mm2` | mm2 | scalar | area whose draft is <= -min_draft_deg (released against pull) |
| `buckets` | table | table | area per draft range: range_deg, area_mm2 |
| `faces` | table | table | per face: ref, min_deg, max_deg, area_mm2 (smallest \|draft\| first) |

## Interpretation

draft = 90 deg - angle(outward normal, pull): +90 faces the pull, 0 a wall parallel to it, -90 faces away.
Face ranges include critical points and edges (a curved face crossing the horizontal reads 0); areas are
integrated on triangles. Mesh faces that fit no primitive use facet normals (method tess).

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_PARAM_RANGE`.

## Example 1

a 10 x 20 x 30 box has vertical sides: 2 (10 + 20) 30 = 1800 mm2 need draft

Pass this object to the MCP tool `cad_call`. For `cadforai measure.draft --json -` send just `params` on stdin.

```json
{
  "op": "measure.draft",
  "params": {
    "min_draft_deg": 1.0,
    "model": "fixture:box",
    "pull": "+z"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_deg": 1e-06,
    "rel": 1e-09
  },
  "data": {
    "area_below_mm2": 1800,
    "buckets": {
      "cols": [
        "range_deg",
        "area_mm2"
      ],
      "rows": [
        [
          [
            -90,
            -45
          ],
          200
        ],
        [
          [
            -45,
            -10
          ],
          0
        ],
        [
          [
            -10,
            -1
          ],
          0
        ],
        [
          [
            -1,
            0
          ],
          0
        ],
        [
          [
            0,
            1
          ],
          1800
        ],
        [
          [
            1,
            10
          ],
          0
        ],
        [
          [
            10,
            45
          ],
          0
        ],
        [
          [
            45,
            90
          ],
          200
        ]
      ]
    },
    "faces": {
      "cols": [
        "ref",
        "min_deg",
        "max_deg",
        "area_mm2"
      ],
      "rows": [
        [
          "box.side[+x]",
          0,
          0,
          600
        ],
        [
          "box.side[+y]",
          0,
          0,
          300
        ],
        [
          "box.side[-x]",
          0,
          0,
          600
        ],
        [
          "box.side[-y]",
          0,
          0,
          300
        ],
        [
          "box.bottom",
          -90,
          -90,
          200
        ],
        [
          "box.top",
          90,
          90,
          200
        ]
      ]
    },
    "min_draft_deg": 0,
    "negative_area_mm2": 200
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.draft@1.0.0",
  "summary": "min draft 0.000 deg at box.side[+x]; 1800.000 mm2 below 1 deg, 200.000 mm2 negative"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `min_draft_deg` | 0.0 | 1e-06 |
| `area_below_mm2` | 1800.0 | 1e-06 |

## Verification

- [`tests/ops/measure/test_draft.py::test_tapered_box_one_degree`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_draft.py)
- [`tests/ops/measure/test_draft.py::test_tapered_box_one_degree_brep`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_draft.py)
- [`tests/ops/measure/test_draft.py::test_cone_half_angle_three`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_draft.py)
- [`tests/ops/measure/test_draft.py::test_cone_half_angle_three_brep`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_draft.py)
- [`tests/ops/measure/test_draft.py::test_vertical_wall_is_zero`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_draft.py)
- [`tests/ops/measure/test_draft.py::test_buckets_and_negative_area`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_draft.py)
- [`tests/ops/measure/test_draft.py::test_pull_direction_tokens`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_draft.py)
- [`tests/ops/measure/test_draft.py::test_sphere_reaches_zero_draft_brep`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_draft.py)
- [`tests/ops/measure/test_draft.py::test_horizontal_cylinder_and_mesh_sphere`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_draft.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.draft --format json`
