# io.usd

Read a USD scene as a labelled millimetre surface.

**Stable** · version 1.0.0

Requires `usd`.

Creates geometry from input parameters.
Output model kind is `surface`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path` | `FileIn` | required | the USD file. |
| `units` | `str \| None` | `null` | override of the stage's metersPerUnit (mm, cm, m, in, ft). |
| `frame` | `float \| None` | `null` | USD stage time code to sample. Defaults to the start code. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `closed` | count | scalar | number of closed oriented prims |
| `scale_applied` | factor | scalar | millimetres per file unit |
| `up_axis` | str | scalar | source up axis |
| `time_code` | factor | scalar | dimensionless sample coordinate on the USD stage timeline |
| `nodes` | table | table | prim paths and triangle counts, closed status and volume |
| `prims` | count | scalar | geometry prims read (meshes and primitive shapes) |
| `tris` | count | scalar | triangles after tessellating primitive shapes |
| `volume_mm3` | mm3 | scalar | volume of the material in the closed prims, overlaps once |

## Interpretation

Applies world transforms and converts Y-up stages to Z-up. Select a time code for animated scenes.
The volume is that of the material in all closed prims: what overlaps or is there twice counts once, and a body
that is inside out is turned round, with a warning. The table gives each prim by itself. Open surfaces have none.
Use local layers in the input folder or a self-contained package. Polygon cages are used for subdivision meshes.

[Diagnostics](../errors.md) include `E_DEP_MISSING`, `E_MODEL_LOAD`, `E_REF_NOT_FOUND`, `E_PATH_OUTSIDE`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_PARAM_RANGE`, `W_UNITS_ASSUMED`, `W_ESTIMATE`, `W_ATTRIBUTES_LOST`, `W_BODIES_FAULTY`.

## Example 1

The bundled USD Cube with size 1 at 0.01 metres per unit has a 10 mm side.

Use the bundled 1 cm USD Cube from templates/case_files/usd_cube.usda.

Pass this object to the MCP tool `cad_call`. For `cadforai io.usd --json -` send just `params` on stdin.

```json
{
  "op": "io.usd",
  "params": {
    "path": "usd_cube.usda"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "closed": 1,
    "nodes": {
      "cols": [
        "path",
        "type",
        "ref",
        "tris",
        "closed",
        "volume_mm3"
      ],
      "rows": [
        [
          "/box",
          "Cube",
          "usd1.prim[0]",
          12,
          true,
          1000
        ]
      ]
    },
    "prims": 1,
    "scale_applied": 10,
    "time_code": 0,
    "tris": 12,
    "up_axis": "Z",
    "volume_mm3": 1000
  },
  "method": "tess",
  "models": {
    "out": "usd1@v1"
  },
  "ok": true,
  "op": "io.usd@1.0.0",
  "summary": "1 prims, 1 closed, 12 triangles"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `prims` | 1 | 0 |
| `volume_mm3` | 1000.0 | 1e-06 |

## Verification

- [`tests/ops/io/test_usd.py::test_formats`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_usd.py)
- [`tests/ops/io/test_usd.py::test_mesh`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_usd.py)
- [`tests/ops/io/test_usd.py::test_local_layers`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_usd.py)
- [`tests/ops/io/test_usd.py::test_a_body_that_is_inside_out_is_turned_round`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_usd.py)

[Related operations](../capabilities.md#io) · [Agent guide](../agent-guide.md) · `cadforai describe io.usd --format json`
