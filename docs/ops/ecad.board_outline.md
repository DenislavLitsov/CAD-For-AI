# ecad.board_outline

Board outline and holes of a KiCad or IDF board file as a sketch.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path` | `FileIn` | required | the board file (.kicad_pcb, .emn). |
| `include_drills` | `bool` | `true` | include footprint drill holes and slots or IDF drilled holes. |
| `include_vias` | `bool` | `false` | include explicitly sized KiCad via drills. |
| `flip_y` | `bool` | `false` | mirror source Y about the X axis. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `format` | str | scalar | source format |
| `entities` | count | scalar | number of sketch entities |
| `thickness_mm` | mm | scalar | board thickness when specified |
| `area_mm2` | mm2 | scalar | board area without the holes |
| `holes` | count | scalar | holes and cut-outs inside the outline |
| `outline_mm` | mm | list | outline points (x, y) |

## Interpretation

Reads one closed perimeter and internal cutouts. Pad drills are included by default. Vias are optional.
The output sketch preserves input XY unless flip_y is set. Use thickness_mm when extruding.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_PATH_OUTSIDE`, `E_PROFILE_INVALID`, `E_MODEL_LOAD`, `W_ESTIMATE`.

## Example 1

a 100 x 80 board with 4 M3 holes of d3.2: 8000 - 4 pi 1.6^2

Use templates/case_files/board_100x80.kicad_pcb with four 3.2 mm mounting holes.

Pass this object to the MCP tool `cad_call`. For `cadforai ecad.board_outline --json -` send just `params` on stdin.

```json
{
  "op": "ecad.board_outline",
  "params": {
    "path": "board_100x80.kicad_pcb"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
  },
  "data": {
    "area_mm2": 7967.83,
    "entities": 5,
    "format": "kicad",
    "holes": 4,
    "outline_mm": [
      [
        0,
        0
      ],
      [
        100,
        0
      ],
      [
        100,
        80
      ],
      [
        0,
        80
      ]
    ],
    "thickness_mm": 1.6
  },
  "method": "analytic",
  "models": {
    "out": "board_outline1@v1"
  },
  "ok": true,
  "op": "ecad.board_outline@1.0.0",
  "summary": "kicad board, 7967.83 mm2 net area, 4 internal openings"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 7967.830091227241 | 0.00796783009122724 |
| `holes` | 4 | 0.0 |

## Verification

- [`tests/ops/ecad/test_board_outline.py::test_board_outline`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/ecad/test_board_outline.py)
- [`tests/ops/ecad/test_board_outline.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/ecad/test_board_outline.py)

[Related operations](../capabilities.md#ecad) · [Agent guide](../agent-guide.md) · `cadforai describe ecad.board_outline --format json`
