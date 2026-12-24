# mesh.smooth

Smooth a mesh with Taubin's filter or along its vertex normals; kept faces stay put.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the mesh (B-reps are tessellated). |
| `iterations` | `int` | `5` | Taubin passes (each a lambda = 0.5 and a mu = -0.53 step); unused by method normals. |
| `keep` | `FaceSel \| None` | `null` | faces whose vertices stay fixed (taubin only), e.g. a mounting face. |
| `method` | `taubin\|normals` | `"taubin"` | taubin (vertices move, triangle count kept) or normals (manifold3d smooth_by_normals: the surface is refined to tess_tol_mm through the original vertices; edges sharper than 60 deg stay sharp). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_delta_pct` | pct | scalar | volume change |
| `max_move_mm` | mm | scalar | largest vertex move (taubin) or distance of a new vertex from the old surface (normals) |
| `tris` | count | scalar | triangles of the result |

## Interpretation

Labels, UV and colour channels and materials are kept. Check mesh.volume_change_pct warns above 2 %: coarse
CAD meshes (few large triangles) collapse under Taubin; remesh them first (mesh.remesh) or pin faces (keep).

## Example 1

Smoothing keeps the triangle count. Compare movement and volume change for this fixture.

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.smooth --json -` send just `params` on stdin.

```json
{
  "op": "mesh.smooth",
  "params": {
    "iterations": 5,
    "model": "fixture:sphere"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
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
        "mesh.volume_change_pct",
        "pass",
        0.1788,
        2,
        1.821
      ]
    ]
  },
  "data": {
    "max_move_mm": 0.08034,
    "tris": 5040,
    "volume_delta_pct": 0.1788
  },
  "method": "exact_mesh",
  "models": {
    "out": "sphere@v1"
  },
  "ok": true,
  "op": "mesh.smooth@1.0.0",
  "summary": "PASS mesh.volume_change_pct 0.1788 pct",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `tris` | 5040 | 0 |
| `max_move_mm` | 0.08 | 0.015 |
| `volume_delta_pct` | 0 | 0.3 |

## Verification

- [`tests/ops/mesh/test_smooth.py::test_taubin_keeps_volume_and_pins`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_smooth.py)
- [`tests/ops/mesh/test_smooth.py::test_noisy_sphere_gets_rounder`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_smooth.py)
- [`tests/ops/mesh/test_smooth.py::test_normals_method`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_smooth.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.smooth --format json`
