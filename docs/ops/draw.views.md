# draw.views

Views of a solid with visible and hidden edges, laid out in first-angle projection.

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid (B-rep: exact hidden-line removal; mesh: feature edges, rays per 0.5 mm); the drawing is saved as <model>-views. |
| `views` | `list[front\|back\|top\|bottom\|left\|right\|iso]` | `["front", "top", "right", "iso"]` | front (looks along +y), back, top (-z), bottom, left, right (-x), iso. |
| `hidden` | `bool` | `true` | draw hidden edges (layers HIDDEN_<view>). |
| `scale` | `float` | `1.0` | drawing scale (2 = twice the size). |
| `gap_mm` | `float mm >0` | `10` | space between views on the drawing. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `views` | table | table | per view: view width_mm height_mm visible_edges hidden_edges hidden_length_mm (drawing size) |

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_DEP_MISSING`, `E_KERNEL_MISMATCH`.

## Example 1

front 10 x 30, top 10 x 20, right 20 x 30

Pass this object to the MCP tool `cad_call`. For `cadforai draw.views --json -` send just `params` on stdin.

```json
{
  "op": "draw.views",
  "params": {
    "model": "fixture:box",
    "views": [
      "front",
      "top",
      "right"
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.5
  },
  "data": {
    "views": {
      "cols": [
        "view",
        "width_mm",
        "height_mm",
        "visible_edges",
        "hidden_edges",
        "hidden_length_mm"
      ],
      "rows": [
        [
          "front",
          10,
          30,
          4,
          0,
          0
        ],
        [
          "top",
          10,
          20,
          4,
          0,
          0
        ],
        [
          "right",
          20,
          30,
          4,
          0,
          0
        ]
      ]
    }
  },
  "method": "sampled",
  "models": {
    "out": "box-views@v1"
  },
  "ok": true,
  "op": "draw.views@1.0.0",
  "summary": "3 view(s): front 10 x 30, top 10 x 20, right 20 x 30"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `views[0].width_mm` | 10.0 | 1e-06 |
| `views[0].height_mm` | 30.0 | 1e-06 |

## Verification

- [`tests/ops/draw/test_views.py::test_box_extents`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_views.py)
- [`tests/ops/draw/test_views.py::test_hidden_hole_brep`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_views.py)
- [`tests/ops/draw/test_views.py::test_hidden_hole_mesh`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_views.py)
- [`tests/ops/draw/test_views.py::test_first_angle_layout`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_views.py)

[Related operations](../capabilities.md#draw) · [Agent guide](../agent-guide.md) · `cadforai describe draw.views --format json`
