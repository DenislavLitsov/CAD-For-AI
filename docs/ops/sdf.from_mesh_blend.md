# sdf.from_mesh_blend

Turn a closed mesh into a signed distance field and round its edges by blend_mm (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | a closed mesh (B-reps are tessellated). |
| `blend_mm` | `float mm >=0` | required | radius of the soft blend on convex and concave edges (0 = the input within the voxel bound). |
| `voxel_mm` | `float mm >0` | `0.25` | grid size of the field; the surface lies within voxel/2 of the blended field's zero level. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the blended solid |

## Interpretation

Lets a mesh join an sdf.sculpt program as a part (smooth union with sculpted parts).

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

no blend reproduces the input within the voxel bound: 10^3 = 1000 +- 1 % at voxel 0.25

```json
{
  "expect": {
    "volume_mm3": [
      1000.0,
      0.01
    ]
  },
  "params": {
    "blend_mm": 0,
    "model": "fixture:cube",
    "voxel_mm": 0.25
  }
}
```

[Related operations](../capabilities.md#sdf) · [Agent guide](../agent-guide.md) · `cadforai describe sdf.from_mesh_blend --format json`
