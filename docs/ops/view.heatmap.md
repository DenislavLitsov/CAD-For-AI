# view.heatmap

Picture per-point values over a model as text shades (thickness, deviation).

**Stable** · version 0.1.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid the values belong to. |
| `metric` | `ResultRef \| dict` | required | r:ID with per-point values, or a step {"op": "measure.thickness", "with": {...}} run on model. |
| `view` | `str` | `"top"` | top, bottom, front, back, left or right. |
| `width` | `int >=8 <=56` | `48` | columns at most. |
| `reduction` | `auto\|min\|max\|max_abs\|local_min` | `"auto"` | aggregation of projected values. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `remeasured` | bool | scalar | original thickness result had no samples and was rerun |
| `sample_min` | factor | scalar | smallest raw sample |
| `sample_max` | factor | scalar | largest raw sample |
| `col_mm` | mm | scalar | horizontal span of a cell |
| `row_mm` | mm | scalar | vertical span of a cell |
| `samples` | count | scalar | points in the original metric |
| `units` | str | scalar | unit for all sample values |
| `reduction` | str | scalar | applied aggregation |
| `text` | str | scalar | the picture: one shade per value band, labelled rows, the value scale |
| `value_min` | factor | scalar | smallest value shown (the metric's own unit) |
| `value_max` | factor | scalar | largest value shown (the metric's own unit) |

## Interpretation

Thickness uses a local minimum over half-wall footprints. Deviation preserves the largest absolute error per cell.
Use min or max for direct cell extrema. The grid preserves unrounded displayed values.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PARAM_MISSING`, `E_KERNEL_MISMATCH`, `E_REF_NOT_FOUND`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_PATH_OUTSIDE`.

## Example 1

Tube OD 20, ID 16 has a 2 mm wall. Minimum projected thickness over local half-wall footprints is 2 mm within the reported 0.1 mm sphere sampling accuracy.

Pass this object to the MCP tool `cad_call`. For `cadforai view.heatmap --json -` send just `params` on stdin.

```json
{
  "op": "view.heatmap",
  "params": {
    "metric": {
      "op": "measure.thickness",
      "with": {
        "method": "sphere"
      }
    },
    "model": "fixture:tube:kernel=brep",
    "view": "top",
    "width": 48
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.1
  },
  "data": {
    "col_mm": 0.5,
    "reduction": "local_min",
    "remeasured": false,
    "row_mm": 1,
    "sample_max": 20,
    "sample_min": 2,
    "samples": 20000,
    "text": "top measure.thickness (local_min)\nx right, y up, 0.5 x 1 mm/cell\nscale 1.99992..1.99992 mm  uniform within precision\n 9.5 |           ##################           |\n 8.5 |        ########################        |\n 7.5 |     ##############################     |\n 6.5 |    #########              #########    |\n 5.5 |  ########                    ########  |\n 4.5 | #######                        ####### |\n 3.5 |#######                          #######|\n 2.5 |######                            ######|\n 1.5 |#####                              #####|\n 0.5 |#####                              #####|\n-0.5 |#####                              #####|\n-1.5 |#####                              #####|\n-2.5 |######                            ######|\n-3.5 |#######                          #######|\n-4.5 | #######                        ####### |\n-5.5 |  ########                    ########  |\n-6.5 |    #########              #########    |\n-7.5 |     ##############################     |\n-8.5 |        ########################        |\n-9.5 |           ##################           |",
    "units": "mm",
    "value_max": 2,
    "value_min": 2
  },
  "files": {
    "grid": ".cadforai/out/r-<id>-heatmap.json"
  },
  "method": "raster",
  "ok": true,
  "op": "view.heatmap@0.1.0",
  "summary": "top local_min: 1.9999 to 1.9999 mm from 20000 samples"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `value_min` | 2.0 | 0.1 |
| `value_max` | 2.0 | 0.1 |

## Verification

- [`tests/ops/view/test_heatmap.py::test_replay`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/view/test_heatmap.py)
- [`tests/ops/view/test_heatmap.py::test_deviation`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/view/test_heatmap.py)

[Related operations](../capabilities.md#view) · [Agent guide](../agent-guide.md) · `cadforai describe view.heatmap --format json`
