# model.diff

What changed from model a to model b: volume, area, size; faces added, removed, moved.

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `a` | `ModelRef` | required | the earlier model (or version), e.g. bracket@v3. |
| `b` | `ModelRef` | required | the later model, e.g. bracket@v4. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `d_volume_mm3` | mm3 | scalar | volume of b minus volume of a |
| `d_area_mm2` | mm2 | scalar | surface area of b minus that of a |
| `d_bbox_mm` | mm | vec3 | bounding-box size of b minus that of a (x, y, z) |
| `faces_added` | ref | list | faces of b matching no face of a |
| `faces_removed` | ref | list | faces of a matching no face of b |
| `faces_moved` | table | table | faces whose surface moved: ref, d_mm (largest first) |
| `faces_changed` | table | table | faces on the same surface with another trim or size: ref, d_area_mm2 |
| `unchanged` | count | scalar | faces that did not change |

## Interpretation

Faces pair by name, then by fingerprint (type, area, centroid, direction, radius; confidence >= 0.9).
moved: the surface itself moved (plane offset, axis line, centre), by d_mm; changed: same surface, other
trim or size; B-reps exact, meshes compare label groups and their fits.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`.

## Example 1

the 10 x 20 x 30 box made 2 mm wider (x -6..6): both x sides move by 1, four faces grow

Pass this object to the MCP tool `cad_call`. For `cadforai model.diff --json -` send just `params` on stdin.

```json
{
  "op": "model.diff",
  "params": {
    "a": "fixture:box",
    "b": "fixture:box:x_mm=12"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 3.8e-05,
    "abs_mm2": 1.5e-06,
    "abs_mm3": 5.5e-05
  },
  "data": {
    "d_area_mm2": 200,
    "d_bbox_mm": [
      2,
      0,
      0
    ],
    "d_volume_mm3": 1200,
    "faces_added": [],
    "faces_changed": {
      "cols": [
        "ref",
        "d_area_mm2"
      ],
      "rows": [
        [
          "box.side[+y]",
          60
        ],
        [
          "box.side[-y]",
          60
        ],
        [
          "box.bottom",
          40
        ],
        [
          "box.top",
          40
        ]
      ]
    },
    "faces_moved": {
      "cols": [
        "ref",
        "d_mm"
      ],
      "rows": [
        [
          "box.side[+x]",
          1
        ],
        [
          "box.side[-x]",
          1
        ]
      ]
    },
    "faces_removed": [],
    "unchanged": 0
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "model.diff@1.0.0",
  "summary": "faces: 2 moved, 4 changed, 0 added, 0 removed, 0 unchanged; volume +1200.000 mm3; largest move 1.000 mm (box.side[+x])"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `d_volume_mm3` | 1200.0 | 1e-06 |
| `unchanged` | 0 | 0 |

## Verification

- [`tests/ops/model/test_diff.py::test_moved_hole_is_listed`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_diff.py)
- [`tests/ops/model/test_diff.py::test_wider_box_moves_one_side`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_diff.py)
- [`tests/ops/model/test_diff.py::test_identical_models_are_unchanged`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_diff.py)
- [`tests/ops/model/test_diff.py::test_added_and_removed_faces`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_diff.py)
- [`tests/ops/model/test_diff.py::test_unnamed_faces_match_by_fingerprint`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_diff.py)
- [`tests/ops/model/test_diff.py::test_small_volume_change_is_reported`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_diff.py)

[Related operations](../capabilities.md#model) · [Agent guide](../agent-guide.md) · `cadforai describe model.diff --format json`
