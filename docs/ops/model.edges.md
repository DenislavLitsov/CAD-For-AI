# model.edges

The named edges of a model: ref, type, length, radius, convexity and dihedral angle.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | a B-rep or a mesh (assemblies: every part's edges; lid/edges(all) selects one part's). |
| `select` | `str` | `"edges(all)"` | selector relative to the model (edges(type=circle), plate.end^hole.wall[0]). |
| `limit` | `int` | `20` | largest number of rows shown. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `edges` | table | table | ref, type, length_mm, r_mm, convex, dihedral_deg |
| `n` | count | scalar | edges the selector matched (the table shows the first `limit`) |

## Interpretation

Edge refs are their two faces joined by ^ (sorted). dihedral_deg is the angle between the face normals
(0 = smooth); convex is true for outside corners, false for inside corners, null when smooth or mixed.
Mesh edges are label-group boundaries: types from line and circle fits, angles from their triangles.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai model.edges --json -` send just `params` on stdin.

```json
{
  "op": "model.edges",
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
    "edges": {
      "cols": [
        "ref",
        "type",
        "length_mm",
        "r_mm",
        "convex",
        "dihedral_deg"
      ],
      "rows": [
        [
          "cube.bottom^cube.side[+x]",
          "line",
          10,
          null,
          true,
          90
        ],
        [
          "cube.bottom^cube.side[+y]",
          "line",
          10,
          null,
          true,
          90
        ],
        [
          "cube.bottom^cube.side[-x]",
          "line",
          10,
          null,
          true,
          90
        ],
        [
          "cube.bottom^cube.side[-y]",
          "line",
          10,
          null,
          true,
          90
        ],
        [
          "cube.side[+x]^cube.side[+y]",
          "line",
          10,
          null,
          true,
          90
        ],
        [
          "cube.side[+x]^cube.side[-y]",
          "line",
          10,
          null,
          true,
          90
        ],
        [
          "cube.side[+x]^cube.top",
          "line",
          10,
          null,
          true,
          90
        ],
        [
          "cube.side[+y]^cube.side[-x]",
          "line",
          10,
          null,
          true,
          90
        ],
        [
          "cube.side[+y]^cube.top",
          "line",
          10,
          null,
          true,
          90
        ],
        [
          "cube.side[-x]^cube.side[-y]",
          "line",
          10,
          null,
          true,
          90
        ],
        [
          "cube.side[-x]^cube.top",
          "line",
          10,
          null,
          true,
          90
        ],
        [
          "cube.side[-y]^cube.top",
          "line",
          10,
          null,
          true,
          90
        ]
      ]
    },
    "n": 12
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "model.edges@1.0.0",
  "summary": "12 edges: 12 line"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `n` | 12 | 0 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai model.edges --json -` send just `params` on stdin.

```json
{
  "op": "model.edges",
  "params": {
    "model": "fixture:cylinder",
    "select": "edges(type=circle)"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `n` | 2 | 0 |

## Verification

- [`tests/ops/model/test_edges.py::test_cube_edges_both_kernels`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_edges.py)
- [`tests/ops/model/test_edges.py::test_bracket_edges_and_limit`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_edges.py)
- [`tests/ops/model/test_edges.py::test_assembly_lists_every_part`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_edges.py)

[Related operations](../capabilities.md#model) · [Agent guide](../agent-guide.md) · `cadforai describe model.edges --format json`
