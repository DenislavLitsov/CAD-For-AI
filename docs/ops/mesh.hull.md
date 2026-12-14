# mesh.hull

The convex hull of meshes and points; the result is one face <feature>.surface.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `models` | `list[MeshIn] \| None` | `null` | meshes to wrap (B-reps are tessellated). |
| `points_mm` | `list[tuple[float, float, float]] \| None` | `null` | extra points to wrap (at least 4 non-coplanar points without models). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the convex hull |

## Interpretation

manifold3d drops face labels in a hull, so the result is named <feature>.surface and W_NAMES_RESET is
warned when the inputs had names. The hull of tessellated input is exact for that tessellation; against the
ideal shapes it is short by at most the inputs' sagitta.

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_PARAM_RANGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.hull --json -` send just `params` on stdin.

```json
{
  "op": "mesh.hull",
  "params": {
    "points_mm": [
      [
        0,
        0,
        0
      ],
      [
        10,
        0,
        0
      ],
      [
        0,
        10,
        0
      ],
      [
        0,
        0,
        10
      ]
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1.7320508075688775e-08,
    "rel": 1e-09
  },
  "data": {
    "volume_mm3": 166.67
  },
  "method": "exact_mesh",
  "models": {
    "out": "hull1@v1"
  },
  "ok": true,
  "op": "mesh.hull@1.0.0",
  "summary": "volume_mm3 166.67"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 166.66666666666666 | 1e-06 |

## Verification

- [`tests/ops/mesh/test_hull.py::test_two_spheres_make_a_capsule`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_hull.py)
- [`tests/ops/mesh/test_hull.py::test_points_hull_is_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_hull.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.hull --format json`
