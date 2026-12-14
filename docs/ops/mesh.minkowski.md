# mesh.minkowski

The Minkowski sum of two meshes (every point of a plus every point of b).

**Beta** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `a` | `MeshIn` | required | the first mesh (B-reps are tessellated). |
| `b` | `MeshIn` | required | the second mesh; its origin is the reference point (centre a sphere on the origin to round a). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the Minkowski sum |

## Interpretation

Exact for the tessellations given; labels are dropped (<feature>.surface, W_NAMES_RESET). Non-convex input
is summed piece by piece (a hull per triangle, then a union): a minute or more for a few hundred triangles,
so the op runs as a heavy job; to grow or round by a ball, mesh.offset is far faster.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.minkowski --json -` send just `params` on stdin.

```json
{
  "op": "mesh.minkowski",
  "params": {
    "a": "fixture:cube",
    "b": "fixture:cube:size_mm=2"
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
    "volume_mm3": 1728
  },
  "method": "exact_mesh",
  "models": {
    "out": "minkowski1@v1"
  },
  "ok": true,
  "op": "mesh.minkowski@1.0.0",
  "summary": "volume_mm3 1728",
  "warn": [
    {
      "code": "W_NAMES_RESET",
      "msg": "minkowski1: minkowski drops entity names; the result is minkowski1.surface"
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 1728.0 | 1e-06 |

## Verification

- [`tests/ops/mesh/test_minkowski.py::test_box_plus_box_is_a_box`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_minkowski.py)
- [`tests/ops/mesh/test_minkowski.py::test_cube_plus_sphere_is_the_rounded_cube`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_minkowski.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.minkowski --format json`
