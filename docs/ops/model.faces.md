# model.faces

The named faces of a model: ref, type, area, centroid, normal or axis, radius.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | a B-rep, mesh or surface (sketches and flats: their entities; assemblies: every part's faces). |
| `select` | `str` | `"faces(all)"` | selector relative to the model (faces(type=cyl), hole.wall[0], lid/faces(all) on assemblies). |
| `limit` | `int` | `20` | largest number of rows shown. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `faces` | table | table | ref, type, area_mm2, centroid_mm, dir (normal or axis), r_mm |
| `n` | count | scalar | faces the selector matched (the table shows the first `limit`) |

## Interpretation

Refs are pasteable selectors (unnamed faces get raw refs face:<id>@<hash8>). Mesh face types come from
primitive fits (fit within 2 x tess_tol_mm, every facet within 20 deg).

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai model.faces --json -` send just `params` on stdin.

```json
{
  "op": "model.faces",
  "params": {
    "model": "fixture:cube"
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
    "faces": {
      "cols": [
        "ref",
        "type",
        "area_mm2",
        "centroid_mm",
        "dir",
        "r_mm"
      ],
      "rows": [
        [
          "cube.top",
          "plane",
          100,
          [
            0,
            0,
            10
          ],
          [
            0,
            0,
            1
          ],
          null
        ],
        [
          "cube.bottom",
          "plane",
          100,
          [
            0,
            0,
            0
          ],
          [
            0,
            0,
            -1
          ],
          null
        ],
        [
          "cube.side[+x]",
          "plane",
          100,
          [
            5,
            0,
            5
          ],
          [
            1,
            0,
            0
          ],
          null
        ],
        [
          "cube.side[-x]",
          "plane",
          100,
          [
            -5,
            0,
            5
          ],
          [
            -1,
            0,
            0
          ],
          null
        ],
        [
          "cube.side[+y]",
          "plane",
          100,
          [
            0,
            5,
            5
          ],
          [
            0,
            1,
            0
          ],
          null
        ],
        [
          "cube.side[-y]",
          "plane",
          100,
          [
            0,
            -5,
            5
          ],
          [
            0,
            -1,
            0
          ],
          null
        ]
      ]
    },
    "n": 6
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "model.faces@1.0.0",
  "summary": "6 faces: 6 plane"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `n` | 6 | 0 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai model.faces --json -` send just `params` on stdin.

```json
{
  "op": "model.faces",
  "params": {
    "model": "fixture:plate_holes",
    "select": "faces(type=cyl)"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `n` | 4 | 0 |

## Verification

- [`tests/ops/model/test_faces.py::test_cube_and_bracket_faces`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_faces.py)
- [`tests/ops/model/test_faces.py::test_select_limit_sketch_and_assembly`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_faces.py)
- [`tests/ops/model/test_faces.py::test_point_cloud_has_no_faces`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_faces.py)

[Related operations](../capabilities.md#model) · [Agent guide](../agent-guide.md) · `cadforai describe model.faces --format json`
