# mesh.retopology

Rebuild a mesh with even, feature-aligned triangles or quads of about edge_mm (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the mesh to rebuild (B-reps are tessellated). |
| `edge_mm` | `float mm >0` | required | target edge length of the new mesh. |
| `quads` | `bool` | `true` | quad-dominant output (pairs of triangles), else triangles only. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `tris` | count | scalar | triangles of the result |
| `quads` | count | scalar | quads of the result (0 when quads is false) |
| `max_dev_mm` | mm | scalar | largest distance between the input and the result surface |
| `area_mm2` | mm2 | scalar | surface area of the result |

## Interpretation

Unlike mesh.remesh (which only splits edges), retopology moves vertices along the surface and flips and
collapses edges for isotropic elements; max_dev_mm is measured like mesh.decimate's Hausdorff distance.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

4 pi r^2 = 1256.637 for r 10 (area within 0.5 %); max_dev_mm <= 0.05 at edge 1 mm (0.025 +- 100 %)

```json
{
  "expect": {
    "area_mm2": [
      1256.637,
      0.005
    ],
    "max_dev_mm": [
      0.025,
      1.0
    ]
  },
  "params": {
    "edge_mm": 1,
    "model": "fixture:sphere:r_mm=10"
  }
}
```

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.retopology --format json`
