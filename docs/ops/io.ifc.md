# io.ifc

Read an IFC building model: one assembly part per element, placed per storey.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `asm`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path` | `FileIn` | required | the IFC file (IFC2X3 or IFC4, STEP physical file). |
| `units` | `str \| None` | `null` | override of the file's length unit (mm, cm, m, in, ft); default the IfcUnitAssignment. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `elements` | count | scalar | building elements read (walls, slabs, columns, ...) |
| `storeys` | count | scalar | building storeys |
| `volume_mm3` | mm3 | scalar | summed volume of the element bodies |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

an IFC4 file with one IfcWall (extruded 1000 x 200 mm rectangle, depth 2500 mm): 1000 x 200 x 2500

```json
{
  "expect": {
    "elements": [
      1.0,
      0.0
    ],
    "storeys": [
      1.0,
      0.0
    ],
    "volume_mm3": [
      500000000.0,
      1e-09
    ]
  },
  "params": {
    "path": "tests/data/io/ifc_wall.ifc"
  }
}
```

[Related operations](../capabilities.md#io) · [Agent guide](../agent-guide.md) · `cadforai describe io.ifc --format json`
