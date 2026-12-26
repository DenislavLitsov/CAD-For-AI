# io.info

What a model file holds from its header and a quick scan: format, unit, counts.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path` | `FileIn \| None` | `null` | the file. |
| `content` | `str \| None` | `null` | inline file text, or base64 of a binary file (instead of path). |
| `format` | `str \| None` | `null` | format name or extension when the extension does not say it. |
| `encoding` | `text\|base64` | `"text"` | text, or base64 for binary content. |

Choose at most one of `path`, `content`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `format` | str | scalar | file format |
| `bytes` | count | scalar | file size |
| `units_declared` | enum | scalar | unit the file declares (null: unitless) |
| `objects` | count | scalar | objects, build items, meshes, products or layers |
| `tris` | count | scalar | triangles (mesh formats) |
| `faces` | count | scalar | faces (B-rep faces, polygon faces) |
| `entities` | count | scalar | entities (STEP records, DXF and SVG shapes, IGES directory entries) |
| `points` | count | scalar | points (point clouds, PLY without faces) |
| `version` | str | scalar | format version or variant (binary/ascii, schema, $ACADVER, application) |
| `helpers` | table | table | 3MF: bodies of a slicer project that io.read leaves out or cuts out: name, role, object |

[Diagnostics](../errors.md) include `E_REF_NOT_FOUND`, `E_PARAM_RANGE`, `E_PARAM_MISSING`, `E_TOO_LARGE`, `E_MODEL_LOAD`.

## Example 1

an inline one-point XYZ cloud (one line, so it runs as shown in any shell)

Pass this object to the MCP tool `cad_call`. For `cadforai io.info --json -` send just `params` on stdin.

```json
{
  "op": "io.info",
  "params": {
    "content": "1 2 3",
    "format": "xyz"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 0
  },
  "data": {
    "bytes": 5,
    "format": "xyz",
    "points": 1
  },
  "method": "analytic",
  "ok": true,
  "op": "io.info@1.0.0",
  "summary": "xyz 5 bytes, no units declared, 1 point"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `points` | 1 | 0 |

## Example 2

an inline ASCII STL tetrahedron: 4 facets, version ascii, no unit

Pass this object to the MCP tool `cad_call`. For `cadforai io.info --json -` send just `params` on stdin.

```json
{
  "op": "io.info",
  "params": {
    "content": "solid t\nfacet normal 0 0 -1\nouter loop\nvertex 0 0 0\nvertex 0 10 0\nvertex 10 0 0\nendloop\nendfacet\nfacet normal 0 -1 0\nouter loop\nvertex 0 0 0\nvertex 10 0 0\nvertex 0 0 10\nendloop\nendfacet\nfacet normal -1 0 0\nouter loop\nvertex 0 0 0\nvertex 0 0 10\nvertex 0 10 0\nendloop\nendfacet\nfacet normal 1 1 1\nouter loop\nvertex 10 0 0\nvertex 0 10 0\nvertex 0 0 10\nendloop\nendfacet\nendsolid t\n",
    "format": "stl"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `tris` | 4 | 0 |
| `objects` | 1 | 0 |

## Example 3

the same tetrahedron as OBJ: 4 polygon faces

Pass this object to the MCP tool `cad_call`. For `cadforai io.info --json -` send just `params` on stdin.

```json
{
  "op": "io.info",
  "params": {
    "content": "v 0 0 0\nv 10 0 0\nv 0 10 0\nv 0 0 10\nf 1 3 2\nf 1 2 4\nf 1 4 3\nf 2 3 4\n",
    "format": "obj"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `tris` | 4 | 0 |
| `faces` | 4 | 0 |

## Example 4

an R2000 DXF with one LINE on layer 0: $INSUNITS 4 = mm, version AC1015

Pass this object to the MCP tool `cad_call`. For `cadforai io.info --json -` send just `params` on stdin.

```json
{
  "op": "io.info",
  "params": {
    "content": "0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1015\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n0\nLINE\n8\n0\n10\n0\n20\n0\n30\n0\n11\n10\n21\n0\n31\n0\n0\nENDSEC\n0\nEOF\n",
    "format": "dxf"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `entities` | 1 | 0 |
| `objects` | 1 | 0 |

## Verification

- [`tests/ops/io/test_info.py::test_stl_counts`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_info.py)
- [`tests/ops/io/test_info.py::test_3mf_unit_and_objects`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_info.py)
- [`tests/ops/io/test_info.py::test_step_header`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_info.py)
- [`tests/ops/io/test_info.py::test_dxf_and_svg_entities`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_info.py)
- [`tests/ops/io/test_info.py::test_xyz_points`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_info.py)

[Related operations](../capabilities.md#io) · [Agent guide](../agent-guide.md) · `cadforai describe io.info --format json`
