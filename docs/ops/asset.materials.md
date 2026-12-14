# asset.materials

Assign named materials to label groups (faces) of a surface.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `surface`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SurfaceIn` | required | the surface or mesh. |
| `assign` | `dict[str, str]` | required | selector -> material name (faces or tags of the model). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `materials` | count | scalar | materials in the model |
| `tris_assigned` | count | scalar | triangles that received a material |

## Interpretation

Produces the model with its material table. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

one material on the label group cube.top: a cube face is 2 triangles

```json
{
  "expect": {
    "materials": [
      1,
      0.0
    ],
    "tris_assigned": [
      2,
      0.0
    ]
  },
  "params": {
    "assign": {
      "cube.top": "paint_red"
    },
    "model": "fixture:cube"
  }
}
```

[Related operations](../capabilities.md#asset) · [Agent guide](../agent-guide.md) · `cadforai describe asset.materials --format json`
