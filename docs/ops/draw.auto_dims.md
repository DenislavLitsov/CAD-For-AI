# draw.auto_dims

Dimension a plate, its through holes and corner radii from its B-rep.

**Stable** · version 0.1.0

Requires `brep`.

Accepted model kinds include flat, sketch, brep.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `target` | `FlatIn` | required | the drawing of the model. |
| `model` | `BrepIn` | required | the B-rep whose features are dimensioned. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the next version of target) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `dims` | table | table | kind value_mm: overall width and height, then per hole its diameter and x, y from the centre, then rest |
| `fully_dimensioned` | bool | scalar | every defining size of the model is dimensioned |

## Interpretation

Requires a matching top view or XY sketch. The table gives signed hole coordinates relative to the centre.
Check fully_dimensioned. Other solids and features can give partial coverage. A drawing that has these
dimensions already stays as it is.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_GEOM_EMPTY`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_KERNEL_MISMATCH`, `E_TOO_LARGE`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`.

## Example 1

the bracket's 60 x 40 plate with a d10 hole 15 from the centre: those sizes come first

Pass this object to the MCP tool `cad_call`. For `cadforai draw.auto_dims --json -` send just `params` on stdin.

```json
{
  "op": "draw.auto_dims",
  "params": {
    "model": "fixture:bracket",
    "target": "fixture:sketch_plate"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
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
        "draw.fully_dimensioned",
        "pass",
        true,
        true,
        null
      ]
    ]
  },
  "data": {
    "dims": {
      "cols": [
        "kind",
        "value_mm",
        "ref"
      ],
      "rows": [
        [
          "width",
          60,
          "x"
        ],
        [
          "height",
          40,
          "y"
        ],
        [
          "diameter",
          10,
          "hole.wall[0]"
        ],
        [
          "x",
          15,
          "hole.wall[0]"
        ],
        [
          "y",
          0,
          "hole.wall[0]"
        ],
        [
          "thickness",
          8,
          "z"
        ],
        [
          "radius",
          2,
          "round.blend[plate.side[s]^plate.side[w]]"
        ],
        [
          "radius",
          2,
          "round.blend[plate.side[n]^plate.side[w]]"
        ],
        [
          "radius",
          2,
          "round.blend[plate.side[e]^plate.side[s]]"
        ],
        [
          "radius",
          2,
          "round.blend[plate.side[e]^plate.side[n]]"
        ]
      ]
    },
    "fully_dimensioned": true
  },
  "method": "exact_brep",
  "models": {
    "out": "sketch_plate-auto_dims@v1"
  },
  "ok": true,
  "op": "draw.auto_dims@0.1.0",
  "summary": "10 dimensions, 1 through holes, complete plate",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `dims[0].value_mm` | 60.0 | 6.000000000000001e-08 |
| `dims[1].value_mm` | 40.0 | 4e-08 |
| `dims[2].value_mm` | 10.0 | 1e-08 |
| `dims[3].value_mm` | 15.0 | 1.5000000000000002e-08 |
| `fully_dimensioned` | True | 0 |

## Verification

- [`tests/ops/draw/test_sheets.py::test_plate`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_sheets.py)
- [`tests/ops/draw/test_sheets.py::test_partial`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_sheets.py)

[Related operations](../capabilities.md#draw) · [Agent guide](../agent-guide.md) · `cadforai describe draw.auto_dims --format json`
