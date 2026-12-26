# measure.summary

The first look at any model: kind, units, size, volume, area, bodies, genus and validity.

**Stable** · version 1.0.0

Accepted model kinds include mesh, surface, pointcloud, brep, sketch, flat, asm, toolpath.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | any model: mesh, surface, point cloud, B-rep (sheets through their solid), sketch, flat, assembly (parts at their home pose) or toolpath. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `kind` | enum | scalar | model kind: mesh surface pointcloud brep sketch flat asm toolpath |
| `units` | str | scalar | unit of every length (mm), with the units source when not native |
| `bodies` | count | scalar | solids (assemblies: parts; sketches and flats: closed profiles) |
| `volume_mm3` | mm3 | scalar | enclosed volume of the solids |
| `area_mm2` | mm2 | scalar | surface area (sketches and flats: area of the closed profiles) |
| `bbox_min_mm` | mm | vec3 | axis-aligned bounding box, min corner |
| `bbox_max_mm` | mm | vec3 | axis-aligned bounding box, max corner |
| `size_mm` | mm | vec3 | bounding box size along x, y, z |
| `genus` | count | scalar | handles (through holes) of the surface |
| `watertight` | bool | scalar | closed surface without open or non-manifold edges |
| `valid` | bool | scalar | kernel validity: B-rep check, manifold, oriented surface, solvable sketch |
| `faces` | count | scalar | named faces (B-rep faces, mesh label groups; sketches and flats: entities) |
| `tris` | count | scalar | triangles (meshes and surfaces) |
| `points` | count | scalar | vertices (meshes, surfaces), points (clouds), moves (toolpaths) |

## Interpretation

Keys that do not apply to a kind are left out (a point cloud has no volume). B-reps are exact (BRepGProp),
meshes polygon-exact; open surfaces report watertight false and no volume, inside-out B-rep solids valid
false and no volume. A file whose bodies are inside out or overlap has the volume of its material and is not
valid (W_BODIES_FAULTY). Models whose units were assumed on import warn W_UNITS_ASSUMED.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai measure.summary --json -` send just `params` on stdin.

```json
{
  "op": "measure.summary",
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
    "area_mm2": 600,
    "bbox_max_mm": [
      5,
      5,
      10
    ],
    "bbox_min_mm": [
      -5,
      -5,
      0
    ],
    "bodies": 1,
    "faces": 6,
    "genus": 0,
    "kind": "mesh",
    "points": 8,
    "size_mm": [
      10,
      10,
      10
    ],
    "tris": 12,
    "units": "mm",
    "valid": true,
    "volume_mm3": 1000,
    "watertight": true
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.summary@1.0.0",
  "summary": "mesh, 10 x 10 x 10 mm, 1 body, V 1000 mm3, A 600 mm2"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 1000.0 | 1e-06 |
| `area_mm2` | 600.0 | 1e-06 |
| `bodies` | 1 | 0 |
| `genus` | 0 | 0 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai measure.summary --json -` send just `params` on stdin.

```json
{
  "op": "measure.summary",
  "params": {
    "model": "fixture:torus"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `genus` | 1 | 0 |

## Verification

- [`tests/ops/measure/test_summary.py::test_cube_mesh_summary`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_summary.py)
- [`tests/ops/measure/test_summary.py::test_bracket_brep_summary`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_summary.py)
- [`tests/ops/measure/test_summary.py::test_every_kind`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_summary.py)
- [`tests/ops/measure/test_summary.py::test_inside_out_brep_is_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_summary.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.summary --format json`
