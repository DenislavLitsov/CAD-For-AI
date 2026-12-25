# draw.dims

Dimension a drawing: overall sizes per view, hole diameters, hole distances (layer DIM).

**Stable** · version 1.0.0

Accepted model kinds include flat, sketch.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `target` | `FlatIn` | required | a flat (views: VISIBLE_<v>/HIDDEN_<v>; other layers each a view) or a sketch. |
| `style` | `overall\|holes\|both` | `"both"` | overall, holes or both. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the next version of target) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `dims` | table | table | dimensions: kind (width height diameter distance) value_mm at_mm ref |

## Interpretation

Values are true sizes (drawing size / the views' scale); holes are circles or circular polygons.

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai draw.dims --json -` send just `params` on stdin.

```json
{
  "op": "draw.dims",
  "params": {
    "style": "overall",
    "target": "fixture:flat_square"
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
    "dims": [
      {
        "at_mm": [
          25,
          -5
        ],
        "kind": "width",
        "ref": "CUT",
        "value_mm": 50
      },
      {
        "at_mm": [
          -5,
          25
        ],
        "kind": "height",
        "ref": "CUT",
        "value_mm": 50
      }
    ]
  },
  "method": "analytic",
  "models": {
    "out": "flat_square@v1"
  },
  "ok": true,
  "op": "draw.dims@1.0.0",
  "summary": "2 dimension(s): 1 width, 1 height"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `dims[0].value_mm` | 50.0 | 1e-06 |
| `dims[1].value_mm` | 50.0 | 1e-06 |

## Verification

- [`tests/ops/draw/test_dims.py::test_box_views`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_dims.py)
- [`tests/ops/draw/test_dims.py::test_holes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_dims.py)
- [`tests/ops/draw/test_dims.py::test_scale`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_dims.py)

[Related operations](../capabilities.md#draw) · [Agent guide](../agent-guide.md) · `cadforai describe draw.dims --format json`
