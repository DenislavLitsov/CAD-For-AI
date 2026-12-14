# measure.topology

Topology counts of a solid or surface: bodies, shells, genus, voids, open edges, faces.

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh, surface.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SurfaceIn` | required | a B-rep (sheets: their solid), a mesh or a surface (any triangles, open ones included). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `bodies` | count | scalar | solids (surfaces: closed or open pieces) |
| `shells` | count | scalar | connected surface pieces (outer skins and void walls) |
| `faces` | count | scalar | named faces (B-rep faces; mesh and surface label groups) |
| `edges` | count | scalar | B-rep edges (seams once); meshes and surfaces: triangle edges |
| `vertices` | count | scalar | B-rep vertices; meshes and surfaces: welded triangle vertices |
| `tris` | count | scalar | meshes and surfaces: triangles |
| `euler` | count | scalar | Euler characteristic of the surface |
| `genus` | count | scalar | handles (through holes) over all shells |
| `voids` | count | scalar | closed cavities (shells beyond one per body) |
| `open_edges` | count | scalar | edges with one adjacent face (holes in the surface) |
| `nonmanifold_edges` | count | scalar | edges with three or more adjacent faces |
| `face_types` | count | map | named faces per type (plane cyl cone sphere torus bspline other) |

## Interpretation

B-reps count their topology (Euler-Poincare V - E + 2F - wires); meshes and surfaces count triangles (tris),
their edges and welded vertices (V - E + tris). genus = (2 shells - euler - boundary loops) / 2. Counts are
exact; edges and vertices differ between a B-rep and its tessellation by nature.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai measure.topology --json -` send just `params` on stdin.

```json
{
  "op": "measure.topology",
  "params": {
    "model": "fixture:torus"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_count": 0
  },
  "data": {
    "bodies": 1,
    "edges": 17472,
    "euler": 0,
    "face_types": {
      "other": 1
    },
    "faces": 1,
    "genus": 1,
    "nonmanifold_edges": 0,
    "open_edges": 0,
    "shells": 1,
    "tris": 11648,
    "vertices": 5824,
    "voids": 0
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.topology@1.0.0",
  "summary": "1 body, genus 1"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `genus` | 1 | 0 |
| `bodies` | 1 | 0 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai measure.topology --json -` send just `params` on stdin.

```json
{
  "op": "measure.topology",
  "params": {
    "model": "fixture:hollow_sphere"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `voids` | 1 | 0 |
| `shells` | 2 | 0 |

## Verification

- [`tests/ops/measure/test_topology.py::test_torus_and_plate_genus`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_topology.py)
- [`tests/ops/measure/test_topology.py::test_hollow_sphere_void`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_topology.py)
- [`tests/ops/measure/test_topology.py::test_open_top_cube_surface`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_topology.py)
- [`tests/ops/measure/test_topology.py::test_brep_counts_and_face_types`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_topology.py)
- [`tests/ops/measure/test_topology.py::test_named_faces_and_exact_counts`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_topology.py)
- [`tests/ops/measure/test_topology.py::test_crosscheck_compares_no_representation_counts`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_topology.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.topology --format json`
