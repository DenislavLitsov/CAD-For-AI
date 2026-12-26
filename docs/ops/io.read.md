# io.read

Read a model file or inline content (units, names, tags, intents restored).

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path` | `FileIn \| None` | `null` | the file. |
| `content` | `str \| None` | `null` | text or base64. |
| `format` | `str \| None` | `null` | e.g. stl. |
| `encoding` | `text\|base64` | `"text"` | of content. |
| `units` | `mm\|cm\|m\|in\|ft \| None` | `null` | file unit; overrides a declared one. |
| `as_kind` | `auto\|mesh\|surface\|pointcloud\|brep\|sketch\|flat\|asm` | `"auto"` | kind wanted. |
| `heal` | `bool` | `false` | run mesh.repair. |
| `params` | `dict[str, float \| str] \| None` | `null` | OpenSCAD -D. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

Choose at most one of `path`, `content`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `kind` | enum | scalar | mesh surface pointcloud brep sketch flat asm |
| `format` | str | scalar | format read |
| `units_source` | enum | scalar | param, file header, sidecar, embedded, native or assumed |
| `scale_applied` | factor | scalar | file units to mm |
| `bodies` | count | scalar | bodies, surface components, solids or parts |
| `faces` | count | scalar | faces, or closed 2D profiles |
| `tris` | count | scalar | triangles |
| `points` | count | scalar | points of a cloud |
| `volume_mm3` | mm3 | scalar | enclosed volume, overlapping bodies once |
| `area_mm2` | mm2 | scalar | 2D profile area, exact for arcs |
| `bbox_min_mm` | mm | vec3 | bounding box min |
| `bbox_max_mm` | mm | vec3 | bounding box max |
| `watertight` | bool | scalar | a valid closed solid: no gaps, bodies face outwards and do not overlap |
| `names` | count | scalar | distinct entity names |
| `restored` | enum | scalar | names/tags/intents from: embedded, sidecar, none |
| `healed` | bool | scalar | heal=true: mesh.repair closed the model (see method and accuracy) |
| `helpers` | table | table | bodies of a slicer project that are no material: name, role, object, left or cut out |

## Interpretation

Bodies that are inside out are turned round and overlapping ones united (W_BODIES_FAULTY names them).

[Diagnostics](../errors.md) include `E_TOO_LARGE`, `W_UNITS_ASSUMED`, `W_NOT_SOLID`, `W_BODIES_FAULTY`.

## Example 1

a one-point XYZ cloud as inline text (one line, so it runs as shown in any shell)

Pass this object to the MCP tool `cad_call`. For `cadforai io.read --json -` send just `params` on stdin.

```json
{
  "op": "io.read",
  "params": {
    "content": "1 2 3",
    "format": "xyz",
    "units": "mm"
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
    "bbox_max_mm": [
      1,
      2,
      3
    ],
    "bbox_min_mm": [
      1,
      2,
      3
    ],
    "format": "xyz",
    "kind": "pointcloud",
    "names": 0,
    "points": 1,
    "restored": "none",
    "scale_applied": 1,
    "units_source": "param"
  },
  "method": "exact_mesh",
  "models": {
    "out": "read1@v1"
  },
  "ok": true,
  "op": "io.read@1.0.0",
  "summary": "pointcloud from inline xyz, size 0 x 0 x 0, 1 point"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `points` | 1 | 0 |

## Example 2

a tetrahedron with 10 mm legs as inline ASCII STL: V = 10^3 / 6

Pass this object to the MCP tool `cad_call`. For `cadforai io.read --json -` send just `params` on stdin.

```json
{
  "op": "io.read",
  "params": {
    "content": "solid t\nfacet normal 0 0 -1\nouter loop\nvertex 0 0 0\nvertex 0 10 0\nvertex 10 0 0\nendloop\nendfacet\nfacet normal 0 -1 0\nouter loop\nvertex 0 0 0\nvertex 10 0 0\nvertex 0 0 10\nendloop\nendfacet\nfacet normal -1 0 0\nouter loop\nvertex 0 0 0\nvertex 0 0 10\nvertex 0 10 0\nendloop\nendfacet\nfacet normal 1 1 1\nouter loop\nvertex 10 0 0\nvertex 0 10 0\nvertex 0 0 10\nendloop\nendfacet\nendsolid t\n",
    "format": "stl",
    "units": "mm"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 166.666667 | 1e-05 |
| `tris` | 4 | 0 |
| `faces` | 4 | 0 |

## Example 3

the tetrahedron without its slanted face: heal=true closes it through mesh.repair (V = 10^3 / 6)

Pass this object to the MCP tool `cad_call`. For `cadforai io.read --json -` send just `params` on stdin.

```json
{
  "op": "io.read",
  "params": {
    "content": "solid t\nfacet normal 0 0 -1\nouter loop\nvertex 0 0 0\nvertex 0 10 0\nvertex 10 0 0\nendloop\nendfacet\nfacet normal 0 -1 0\nouter loop\nvertex 0 0 0\nvertex 10 0 0\nvertex 0 0 10\nendloop\nendfacet\nfacet normal -1 0 0\nouter loop\nvertex 0 0 0\nvertex 0 0 10\nvertex 0 10 0\nendloop\nendfacet\nendsolid t\n",
    "format": "stl",
    "heal": true,
    "units": "mm"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 166.666667 | 1e-05 |
| `healed` | 1 | 0 |

## Example 4

a 10 x 5 mm rectangle as inline SVG (viewBox in mm): one profile, A = 10 x 5

Pass this object to the MCP tool `cad_call`. For `cadforai io.read --json -` send just `params` on stdin.

```json
{
  "op": "io.read",
  "params": {
    "content": "<svg xmlns=\"http://www.w3.org/2000/svg\" width=\"10mm\" height=\"5mm\" viewBox=\"0 0 10 5\"><rect width=\"10\" height=\"5\"/></svg>",
    "format": "svg"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 50.0 | 1e-09 |
| `faces` | 1 | 0 |

## Verification

- [`tests/ops/io/test_read.py::test_xyz_cloud`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_read.py)
- [`tests/ops/io/test_read.py::test_heal`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_read.py)
- [`tests/ops/io/test_read.py::test_open_stl`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_read.py)
- [`tests/ops/io/test_read.py::test_box_round_trips_every_mesh_format`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_read.py)
- [`tests/ops/io/test_read.py::test_step_inch_box_volume`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_read.py)
- [`tests/ops/io/test_read.py::test_gltf_metre_cube_reads_as_1000_mm`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_read.py)
- [`tests/ops/io/test_read.py::test_3mf_inch_unit_scales_by_25_4`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_read.py)
- [`tests/ops/io/test_read.py::test_stl_units_assumed_and_inch`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_read.py)
- [`tests/ops/io/test_read.py::test_inline_content_equals_file`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_read.py)
- [`tests/ops/io/test_read.py::test_names_tags_intents_round_trip`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_read.py)
- [`tests/ops/io/test_read.py::test_textured_glb_keeps_uvs_and_materials`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_read.py)
- [`tests/ops/io/test_read.py::test_dxf_reads_as_sketch_with_exact_area`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_read.py)
- [`tests/ops/io/test_bodies.py::test_faulty_bodies_are_put_right_in_every_format`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_bodies.py)
- [`tests/ops/io/test_bodies.py::test_scaled_and_mirrored_copies_on_a_plate`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_bodies.py)
- [`tests/ops/io/test_bodies.py::test_helper_bodies_of_a_project_are_no_material`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_bodies.py)

[Related operations](../capabilities.md#io) · [Agent guide](../agent-guide.md) · `cadforai describe io.read --format json`
