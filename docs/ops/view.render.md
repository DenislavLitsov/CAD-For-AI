# view.render

Render PNG pictures of a model; prefer view.ascii, which costs fewer tokens.

**Stable** · version 1.0.0

Requires `render`.

Accepted model kinds include mesh, surface, brep, pointcloud, sketch, flat, asm.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | any model: solid, surface, point cloud, sketch, flat or assembly (home pose). |
| `views` | `list[str]` | `["iso"]` | iso, top, bottom, front, back, left or right; one PNG each. |
| `size_px` | `int >=64 <=4096` | `800` | width and height of each picture. |
| `highlight` | `ResultRef \| None` | `null` | a result whose findings are drawn as red points lettered A..E in their order. |
| `inline` | `bool` | `false` | MCP returns the pictures as images too (the only image output of the server). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `views` | str | list | the rendered views, one PNG each in files |

## Interpretation

Parallel projection at the centre of the bounding box; the files are listed under files.<view>.

[Diagnostics](../errors.md) include `E_DEP_MISSING`, `E_PARAM_RANGE`, `E_KERNEL_MISMATCH`, `E_REF_NOT_FOUND`.

## Example 1

Render two PNGs at 128 pixels and check their named directions.

Pass this object to the MCP tool `cad_call`. For `cadforai view.render --json -` send just `params` on stdin.

```json
{
  "op": "view.render",
  "params": {
    "model": "fixture:cube",
    "size_px": 128,
    "views": [
      "iso",
      "top"
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "views": [
      "iso",
      "top"
    ]
  },
  "files": {
    "iso": ".cadforai/out/r-<id>-iso.png",
    "top": ".cadforai/out/r-<id>-top.png"
  },
  "method": "render",
  "ok": true,
  "op": "view.render@1.0.0",
  "summary": "2 PNG views iso, top at 128 px"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `views[0]` | iso | 0 |
| `views[1]` | top | 0 |

## Verification

- [`tests/ops/view/test_render.py::test_render_writes_pngs`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/view/test_render.py)
- [`tests/ops/view/test_render.py::test_render_highlights_findings`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/view/test_render.py)

[Related operations](../capabilities.md#view) · [Agent guide](../agent-guide.md) · `cadforai describe view.render --format json`
