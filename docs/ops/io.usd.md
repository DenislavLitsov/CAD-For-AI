# io.usd

Read a USD stage (usda, usdc, usdz): a surface, or an assembly of its prims.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `surface`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path` | `FileIn` | required | the USD file. |
| `units` | `str \| None` | `null` | override of the stage's metersPerUnit (mm, cm, m, in, ft). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `prims` | count | scalar | geometry prims read (meshes and primitive shapes) |
| `tris` | count | scalar | triangles after tessellating primitive shapes |
| `volume_mm3` | mm3 | scalar | enclosed volume of the closed prims |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a USD Cube of size 1 with metersPerUnit 0.01: 1 unit = 10 mm, V = 10^3

```json
{
  "expect": {
    "prims": [
      1.0,
      0.0
    ],
    "volume_mm3": [
      1000.0,
      1e-09
    ]
  },
  "params": {
    "path": "tests/data/io/usd_cube.usda"
  }
}
```

[Related operations](../capabilities.md#io) · [Agent guide](../agent-guide.md) · `cadforai describe io.usd --format json`
