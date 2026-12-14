# view.ascii

Picture a model as text: depth shades for solids, outlines for sketches and flats.

**Stable** · version 1.0.0

Accepted model kinds include mesh, surface, brep, sketch, flat, asm.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SurfaceIn \| SketchIn \| AsmIn` | required | a solid, surface, assembly, sketch or flat. |
| `view` | `top\|bottom\|front\|back\|left\|right` | `"top"` | direction looked from (sketches, flats: own plane). |
| `width` | `int >=8 <=56` | `48` | columns at most (about 250 tokens). |
| `mark` | `ResultRef \| None` | `null` | r:ID whose first 5 findings are lettered A..E. |
| `section_mm` | `float mm \| None` | `null` | cut across the view axis here; shows the far part. |
| `pose` | `dict[str, float \| str]` | `{}` | assembly joint values, e.g. {"hinge": "90deg"}. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `text` | str | scalar | the picture: header, labelled rows, finding letters |
| `col_mm` | mm | scalar | column pitch |
| `row_mm` | mm | scalar | row pitch |
| `depth_range_mm` | mm | vec2 | far and near ends of the shade ramp along the view axis |
| `marks` | table | table | letter, at_mm, code and ref of each lettered finding |

## Interpretation

A cell is drawn when half its 4 x 4 samples are covered; thinner parts show one cell wide.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_PARAM_RANGE`, `E_REF_NOT_FOUND`, `E_GEOM_EMPTY`.

## Example 1

a 10 x 20 mm box seen from above: 10 columns of 1 mm, 10 rows of 2 mm

Pass this object to the MCP tool `cad_call`. For `cadforai view.ascii --json -` send just `params` on stdin.

```json
{
  "op": "view.ascii",
  "params": {
    "model": "fixture:box",
    "view": "top",
    "width": 40
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1
  },
  "data": {
    "col_mm": 1,
    "depth_range_mm": [
      0,
      30
    ],
    "marks": {
      "cols": [
        "letter",
        "at_mm",
        "code",
        "ref"
      ],
      "rows": []
    },
    "row_mm": 2,
    "text": "top: x -5..5 mm, 1 col = 1 mm; y 10..-10 mm, 1 row = 2 mm;\nshade .:-=+*#%@ = z 0..30 mm (far..near)\n   +----------+\n 9 |@@@@@@@@@@|\n 7 |@@@@@@@@@@|\n 5 |@@@@@@@@@@|\n 3 |@@@@@@@@@@|\n 1 |@@@@@@@@@@|\n-1 |@@@@@@@@@@|\n-3 |@@@@@@@@@@|\n-5 |@@@@@@@@@@|\n-7 |@@@@@@@@@@|\n-9 |@@@@@@@@@@|\n   +----------+"
  },
  "method": "raster",
  "ok": true,
  "op": "view.ascii@1.0.0",
  "summary": "top view 10 x 10 cells, 1 col = 1 mm, 1 row = 2 mm"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `col_mm` | 1.0 | 1e-09 |
| `row_mm` | 2.0 | 1e-09 |

## Verification

- [`tests/ops/view/test_ascii.py::test_box_top_view_is_full`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/view/test_ascii.py)
- [`tests/ops/view/test_ascii.py::test_section_shades_the_cut`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/view/test_ascii.py)
- [`tests/ops/view/test_ascii.py::test_envelope_within_budget`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/view/test_ascii.py)
- [`tests/ops/view/test_ascii.py::test_letters_follow_finding_order`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/view/test_ascii.py)
- [`tests/ops/view/test_ascii.py::test_sketch_renders_its_outline`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/view/test_ascii.py)
- [`tests/ops/view/test_ascii.py::test_assembly_renders_at_a_pose`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/view/test_ascii.py)

[Related operations](../capabilities.md#view) · [Agent guide](../agent-guide.md) · `cadforai describe view.ascii --format json`
