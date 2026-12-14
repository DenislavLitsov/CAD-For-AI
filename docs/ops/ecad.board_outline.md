# ecad.board_outline

Board outline and holes of a KiCad or IDF board file as a sketch.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path` | `FileIn` | required | the board file (.kicad_pcb, .emn). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | board area without the holes |
| `holes` | count | scalar | holes and cut-outs inside the outline |
| `outline_mm` | mm | list | outline points (x, y) |

## Interpretation

Produces a sketch of the outline and the holes. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a 100 x 80 board with 4 M3 holes of d3.2: 8000 - 4 pi 1.6^2

```json
{
  "expect": {
    "area_mm2": [
      7967.830091227241,
      1e-06
    ],
    "holes": [
      4,
      0.0
    ]
  },
  "params": {
    "path": "board_100x80.kicad_pcb"
  }
}
```

[Related operations](../capabilities.md#ecad) · [Agent guide](../agent-guide.md) · `cadforai describe ecad.board_outline --format json`
