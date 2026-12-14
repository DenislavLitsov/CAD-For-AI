# view.heatmap

Picture per-point values over a model as text shades (thickness, deviation).

**Reserved interface. A provider is required before this operation can run.** · version 0.1.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid the values belong to. |
| `metric` | `ResultRef \| dict` | required | r:ID with per-point values, or a step {"op": "measure.thickness", "with": {...}} run on model. |
| `view` | `str` | `"top"` | top, bottom, front, back, left or right. |
| `width` | `int >=8 <=56` | `48` | columns at most. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `text` | str | scalar | the picture: one shade per value band, labelled rows, the value scale |
| `value_min` | factor | scalar | smallest value shown (the metric's own unit) |
| `value_max` | factor | scalar | largest value shown (the metric's own unit) |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

measure.thickness method=sphere (largest inscribed sphere through each point) of the tube od 20, id 16, h 20: every point lies in a wall (20 - 16) / 2 = 2 mm thick, so the map is uniform 2 mm; tolerance 0.1 mm = the voxel EDT's accuracy (default voxel 0.2 mm / 2)

```json
{
  "expect": {
    "value_max": [
      2.0,
      0.05
    ],
    "value_min": [
      2.0,
      0.05
    ]
  },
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

[Related operations](../capabilities.md#view) · [Agent guide](../agent-guide.md) · `cadforai describe view.heatmap --format json`
