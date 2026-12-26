# io.ifc

Read physical IFC elements into a placed assembly with storey names.

**Stable** · version 1.0.0

Requires `ifc`.

Creates geometry from input parameters.
Output model kind is `asm`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path` | `FileIn` | required | the IFC file (IFC2X3 or IFC4, STEP physical file). |
| `units` | `str \| None` | `null` | override of the file's length unit (mm, cm, m, in, ft); default the IfcUnitAssignment. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `scale_applied` | factor | scalar | millimetres per file length unit |
| `ifc_schema` | str | scalar | IFC schema identifier |
| `parts` | table | table | part keys, element IDs, names, storeys, triangles and volumes |
| `skipped` | table | table | element keys and reasons for omitting geometry |
| `elements` | count | scalar | building elements read (walls, slabs, columns, ...) |
| `storeys` | count | scalar | building storeys |
| `volume_mm3` | mm3 | scalar | summed volume of the elements |

## Interpretation

IFC2X3 and IFC4 STEP files. Units default to IfcUnitAssignment. Review skipped elements before use.
Each element is a valid solid: mirrored copies count like any other, bodies of an element that overlap are united
and those written inside out are turned round, with a warning. The volumes of the elements are added up. The
assembly preserves world placement and element identifiers.

[Diagnostics](../errors.md) include `E_DEP_MISSING`, `E_MODEL_LOAD`, `E_REF_NOT_FOUND`, `E_PATH_OUTSIDE`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_PARAM_RANGE`, `W_UNITS_ASSUMED`, `W_ATTRIBUTES_LOST`, `W_BODIES_FAULTY`.

## Example 1

The bundled IFC wall is 1000 x 200 x 2500 mm on one storey.

Use the bundled IFC4 wall from templates/case_files/ifc_wall.ifc.

Pass this object to the MCP tool `cad_call`. For `cadforai io.ifc --json -` send just `params` on stdin.

```json
{
  "op": "io.ifc",
  "params": {
    "path": "ifc_wall.ifc"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "elements": 1,
    "ifc_schema": "IFC4",
    "parts": {
      "cols": [
        "part",
        "type",
        "global_id",
        "name",
        "storey",
        "tris",
        "volume_mm3"
      ],
      "rows": [
        [
          "wall_60",
          "IfcWall",
          "2cT5ewbiv5ROA6XdjIyQhC",
          "Wall 1000 x 200 x 2500",
          "Ground floor",
          12,
          500000000
        ]
      ]
    },
    "scale_applied": 1,
    "skipped": {
      "cols": [
        "part",
        "type",
        "reason"
      ],
      "rows": []
    },
    "storeys": 1,
    "volume_mm3": 500000000
  },
  "method": "tess",
  "models": {
    "out": "ifc1@v1"
  },
  "ok": true,
  "op": "io.ifc@1.0.0",
  "summary": "1 elements, 1 storeys, 0 skipped"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `elements` | 1.0 | 0.0 |
| `storeys` | 1.0 | 0.0 |
| `volume_mm3` | 500000000.0 | 0.5 |

## Verification

- [`tests/ops/io/test_ifc.py::test_import`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_ifc.py)
- [`tests/ops/io/test_ifc.py::test_placement`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_ifc.py)
- [`tests/ops/io/test_ifc.py::test_a_mirrored_leaf_of_a_double_door_counts`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_ifc.py)
- [`tests/ops/io/test_ifc.py::test_overlapping_bodies_of_an_element_count_once`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/io/test_ifc.py)

[Related operations](../capabilities.md#io) · [Agent guide](../agent-guide.md) · `cadforai describe io.ifc --format json`
