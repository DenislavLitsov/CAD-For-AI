# io.write

Write a model to a file (format from the extension); names, tags and intents persist.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | the model. |
| `path` | `FileOut` | required | file in the workspace. |
| `format` | `str \| None` | `null` | format when not the extension. |
| `units` | `mm\|cm\|m\|in` | `"mm"` | file unit (glTF: m). |
| `tol_mm` | `float mm >0` | `0.01` | B-rep tessellation chord. |
| `angle_deg` | `float deg` | `2.0` | B-rep tessellation angle. |
| `binary` | `bool` | `true` | binary STL/PLY. |
| `layers` | `dict[str, str] \| None` | `null` | DXF/SVG {old: new}; "" drops. |
| `sidecar` | `bool` | `true` | write <file>.cadforai.json. |
| `sheet` | `solid\|shell` | `"solid"` | sheet parts: solid or shell. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `path` | path | scalar | the file written, workspace-relative |
| `format` | str | scalar | file format written |
| `bytes` | count | scalar | size of the file (with its material and texture files) |
| `tris` | count | scalar | triangles written (mesh formats) |
| `faces` | count | scalar | named faces written (mesh formats, B-rep faces) |
| `entities` | count | scalar | entities written (DXF, SVG), points (XYZ, PTS), objects (3MF) |
| `units` | enum | scalar | unit of the file's coordinates |
| `sidecar` | path | scalar | the sidecar <file>.cadforai.json, when one was written |

[Diagnostics](../errors.md) include `E_PATH_OUTSIDE`, `E_KERNEL_MISMATCH`, `W_LOW_RESOLUTION`, `W_ATTRIBUTES_LOST`.

## Example 1

a 10 x 20 x 30 box as binary STL with a sidecar of its face names

Pass this object to the MCP tool `cad_call`. For `cadforai io.write --json -` send just `params` on stdin.

```json
{
  "op": "io.write",
  "params": {
    "model": "fixture:box",
    "path": "out/box.stl"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-09
  },
  "data": {
    "bytes": 684,
    "faces": 6,
    "format": "stl",
    "path": "out/box.stl",
    "sidecar": "out/box.stl.cadforai.json",
    "tris": 12,
    "units": "mm"
  },
  "files": {
    "out": "out/box.stl",
    "sidecar": "out/box.stl.cadforai.json"
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "io.write@1.0.0",
  "summary": "wrote out/box.stl, stl 684 bytes, 12 tris"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `tris` | 12 | 0 |

## Example 2

3MF with the names, tags and intents inside

Pass this object to the MCP tool `cad_call`. For `cadforai io.write --json -` send just `params` on stdin.

```json
{
  "op": "io.write",
  "params": {
    "model": "fixture:box",
    "path": "out/box.3mf",
    "units": "mm"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `tris` | 12 | 0 |

## Verification

- [`tests/ops/io/test_write.py::test_box_writes_every_mesh_format`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_write.py)
- [`tests/ops/io/test_write.py::test_dxf_plate_with_holes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_write.py)
- [`tests/ops/io/test_write.py::test_svg_viewbox_is_the_bounding_box`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_write.py)
- [`tests/ops/io/test_write.py::test_brep_to_stl_reports_tessellation`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_write.py)
- [`tests/ops/io/test_write.py::test_step_inch_round_trip`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_write.py)
- [`tests/ops/io/test_write.py::test_sidecar_false_writes_none`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_write.py)

[Related operations](../capabilities.md#io) · [Agent guide](../agent-guide.md) · `cadforai describe io.write --format json`
