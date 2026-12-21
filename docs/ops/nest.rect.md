# nest.rect

Pack part footprints by bounding rectangles on rectangular stock.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep, flat, sketch.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `parts` | `list[ModelRef]` | required | the parts (flat outlines, or solids by their footprint); repeat a ref for several copies. |
| `sheet_mm` | `tuple[float, float] mm` | required | sheet size (x, y). |
| `gap_mm` | `float mm >=0` | `0` | clearance between parts and to the sheet edge. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `placements` | table | table | zero-based part index, one-based sheet, rotation then translation and net area |
| `min_gap_mm` | mm | scalar | minimum pair distance on a shared sheet, null without pairs |
| `min_edge_mm` | mm | scalar | minimum gap to a sheet boundary |
| `placed` | count | scalar | parts placed |
| `sheets` | count | scalar | sheets used |
| `utilisation_ratio` | ratio | scalar | part area over the area of the sheets used |

## Interpretation

Uses a deterministic bottom-left heuristic. The result has one SHEET_n layer per sheet.
Inputs are sketches, CUT or OUTLINE drawings, unfolded sheet metal or XY projections of solids.
Check placements, min_gap_mm and min_edge_mm before tool compensation. Optimality is not guaranteed.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_KERNEL_MISMATCH`, `E_GEOM_OP_FAILED`.

## Example 1

4 squares of 50 x 50 fill a 100 x 100 sheet: 4 x 2500 / 10000 = 1.0

Pass this object to the MCP tool `cad_call`. For `cadforai nest.rect --json -` send just `params` on stdin.

```json
{
  "op": "nest.rect",
  "params": {
    "gap_mm": 0,
    "parts": [
      "fixture:box:x_mm=50,y_mm=50,z_mm=3",
      "fixture:box:x_mm=50,y_mm=50,z_mm=3",
      "fixture:box:x_mm=50,y_mm=50,z_mm=3",
      "fixture:box:x_mm=50,y_mm=50,z_mm=3"
    ],
    "sheet_mm": [
      100,
      100
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.01
  },
  "data": {
    "min_edge_mm": 0,
    "min_gap_mm": 0,
    "placed": 4,
    "placements": {
      "cols": [
        "part",
        "sheet",
        "rotation_deg",
        "translate_mm",
        "area_mm2"
      ],
      "rows": [
        [
          0,
          1,
          0,
          [
            25,
            25
          ],
          2500
        ],
        [
          1,
          1,
          0,
          [
            75,
            25
          ],
          2500
        ],
        [
          2,
          1,
          0,
          [
            25,
            75
          ],
          2500
        ],
        [
          3,
          1,
          0,
          [
            75,
            75
          ],
          2500
        ]
      ]
    },
    "sheets": 1,
    "utilisation_ratio": 1
  },
  "method": "sampled",
  "models": {
    "out": "rect1@v1"
  },
  "ok": true,
  "op": "nest.rect@1.0.0",
  "summary": "4 parts on 1 sheets, 100% material use"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `placed` | 4 | 0.0 |
| `sheets` | 1 | 0.0 |
| `utilisation_ratio` | 1.0 | 1e-09 |

## Verification

- [`tests/ops/nest/test_pack.py::test_rect`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/nest/test_pack.py)
- [`tests/ops/nest/test_pack.py::test_bad_stock`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/nest/test_pack.py)

[Related operations](../capabilities.md#nest) · [Agent guide](../agent-guide.md) · `cadforai describe nest.rect --format json`
