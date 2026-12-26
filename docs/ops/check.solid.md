# check.solid

Is it a valid solid? Holes, non-manifold edges, duplicates, crossings and slivers.

**Stable** · version 1.0.0

Accepted model kinds include surface, mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SurfaceIn` | required | the triangles to check (surface, mesh, file) or a B-rep (BRepCheck and BOPAlgo, plus its tessellation for slivers). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `valid` | bool | scalar | closed, manifold, oriented outward, a body, no duplicates, crossings or slivers |
| `watertight` | bool | scalar | no open or non-manifold edges and no duplicate triangles |
| `manifold` | bool | scalar | every edge has at most two consistently oriented triangles |
| `bodies` | count | scalar | separate pieces of material (B-rep: solids) |
| `open_edges` | count | scalar | edges used by one triangle (B-rep: free edges) |
| `nonmanifold_edges` | count | scalar | edges used by more than two triangles or faces |
| `duplicate_tris` | count | scalar | triangles repeating an earlier triangle's vertices |
| `degenerate_tris` | count | scalar | zero-area triangles |
| `slivers` | count | scalar | regions thinner than 0.01 mm (null for open surfaces) |
| `self_intersections` | count | scalar | crossing triangle pairs (B-rep: self-intersecting faces) |

## Interpretation

Every body has to face outwards and to keep clear of the others: one that is inside out, there twice, overlaps
another or lies in its material is invalid (SOLID_INSIDE_OUT, SOLID_OVERLAP). Bodies that only touch, real
cavities and loose bodies in them are fine. Nothing is repaired, and a file is judged as it is written:
mesh.repair and io.read put the bodies right.
Vertices are welded by exact position. Duplicate triangles stay in the edge counts, so a duplicated face
also makes its edges non-manifold. Slivers are regions thinner than 0.01 mm (inward rays from every
triangle), for closed meshes only. Degenerate triangles warn; they do not make it invalid.

[Diagnostics](../errors.md) include `SOLID_OPEN_EDGES`, `SOLID_NONMANIFOLD`, `SOLID_DUPLICATE`, `SOLID_DEGENERATE`, `SOLID_FLIPPED`, `SOLID_SELF_INTERSECTION`, `SOLID_SLIVER`, `SOLID_INSIDE_OUT`, `SOLID_OVERLAP`, `SOLID_BREP_INVALID`, `SOLID_BREP_INSIDE_OUT`, `SOLID_BREP_SELF_INTERSECTION`, `SOLID_BREP_SMALL_EDGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai check.solid --json -` send just `params` on stdin.

```json
{
  "op": "check.solid",
  "params": {
    "model": "fixture:cube"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.01,
    "rel": 1e-09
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
      ],
      [
        "solid.bodies",
        "pass",
        1,
        1,
        0
      ],
      [
        "solid.open_edges",
        "pass",
        0,
        0,
        0
      ],
      [
        "solid.nonmanifold_edges",
        "pass",
        0,
        0,
        0
      ],
      [
        "solid.duplicate_tris",
        "pass",
        0,
        0,
        0
      ],
      [
        "solid.self_intersections",
        "pass",
        0,
        0,
        0
      ],
      [
        "solid.slivers",
        "pass",
        0,
        0,
        0
      ],
      [
        "solid.degenerate_tris",
        "pass",
        0,
        0,
        0
      ]
    ]
  },
  "data": {
    "bodies": 1,
    "degenerate_tris": 0,
    "duplicate_tris": 0,
    "manifold": true,
    "nonmanifold_edges": 0,
    "open_edges": 0,
    "self_intersections": 0,
    "slivers": 0,
    "valid": true,
    "watertight": true
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "check.solid@1.0.0",
  "summary": "PASS bodies 1; valid",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `open_edges` | 0 | 0 |
| `bodies` | 1 | 0 |
| `slivers` | 0 | 0 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai check.solid --json -` send just `params` on stdin.

```json
{
  "op": "check.solid",
  "params": {
    "model": "fixture:two_boxes"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `bodies` | 2 | 0 |

## Verification

- [`tests/ops/check/test_solid.py::test_clean_cube_passes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_solid.py)
- [`tests/ops/check/test_solid.py::test_duplicated_face_is_counted_and_nonmanifold`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_solid.py)
- [`tests/ops/check/test_solid.py::test_coplanar_cut_sliver_is_found`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_solid.py)
- [`tests/ops/check/test_solid.py::test_open_surface_counts_its_hole`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_solid.py)
- [`tests/ops/check/test_solid.py::test_crossing_bodies_self_intersect`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_solid.py)
- [`tests/ops/check/test_solid.py::test_every_body_is_judged`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_solid.py)
- [`tests/ops/check/test_solid.py::test_invalid_input_never_passes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_solid.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.solid --format json`
