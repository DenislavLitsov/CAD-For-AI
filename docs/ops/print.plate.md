# print.plate

Prepare an editable print bed and check spacing, overlap, edge margin and build height.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep, asm, surface.
Output model kind is `asm`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `models` | `dict[str, ModelRef]` | required | instance name to solid or assembly reference. Repeat a reference for copies. |
| `placements` | `dict[str, dict] \| None` | `null` | per instance, part for assemblies, face down, rotate_deg [x,y,z], at_mm [x,y]. |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | printer profile for the build volume. |
| `bed_mm` | `list[float >0] \| None` | `null` | optional rectangular [width,depth,height] instead of the printer profile. |
| `gap_mm` | `float mm >=0` | `5` | minimum XY footprint clearance. Touching is always flagged. |
| `edge_mm` | `float mm >=0` | `2.5` | minimum distance to each bed edge. |
| `rotate` | `bool` | `true` | allow an extra quarter turn when arranging automatically. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `ready` | bool | scalar | parts on bed, within build volume and clear of each other |
| `bed_mm` | mm | vec3 | rectangular width, depth and build height |
| `gap_mm` | mm | scalar | requested space between projected footprints |
| `edge_mm` | mm | scalar | requested edge margin |
| `min_gap_mm` | mm | scalar | smallest projected gap, null for a single part |
| `min_edge_mm` | mm | scalar | closest bed edge, negative if outside |
| `placed` | table | table | instance, centre, XYZ rotation and size in mm |
| `issues` | table | table | overlaps, contacts and shortfalls with instance names |

## Interpretation

Omit every at_mm for shelf packing. Otherwise set every footprint centre from the lower left.
Assembly parts use their local frames. A planar face can face down, then turn about Z.
Inspect ready before slicing models.out. Checks concern geometry, excluding supports and travel.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_REF_NOT_FOUND`, `E_KERNEL_MISMATCH`, `E_GEOM_OP_FAILED`.

## Example 1

Two 10 mm cubes on one editable plate. Their projected footprints are 5 mm apart.

Pass this object to the MCP tool `cad_call`. For `cadforai print.plate --json -` send just `params` on stdin.

```json
{
  "op": "print.plate",
  "params": {
    "models": {
      "left": "fixture:cube",
      "right": "fixture:cube"
    },
    "placements": {
      "left": {
        "at_mm": [
          20,
          20
        ]
      },
      "right": {
        "at_mm": [
          35,
          20
        ]
      }
    }
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
  },
  "checks": {
    "cols": [
      "id",
      "status",
      "value",
      "limit",
      "margin"
    ],
    "rows": [
      [
        "print.plate_ready",
        "pass",
        true,
        true,
        null
      ]
    ]
  },
  "data": {
    "bed_mm": [
      220,
      220,
      250
    ],
    "edge_mm": 2.5,
    "gap_mm": 5,
    "issues": {
      "cols": [
        "kind",
        "parts",
        "shortfall_mm",
        "overlap_mm2",
        "message"
      ],
      "rows": []
    },
    "min_edge_mm": 15,
    "min_gap_mm": 5,
    "placed": {
      "cols": [
        "name",
        "at_mm",
        "rotate_deg",
        "size_mm"
      ],
      "rows": [
        [
          "left",
          [
            20,
            20
          ],
          [
            0,
            0,
            0
          ],
          [
            10,
            10,
            10
          ]
        ],
        [
          "right",
          [
            35,
            20
          ],
          [
            0,
            0,
            0
          ],
          [
            10,
            10,
            10
          ]
        ]
      ]
    },
    "ready": true
  },
  "method": "exact_mesh",
  "models": {
    "out": "plate1@v1"
  },
  "ok": true,
  "op": "print.plate@1.0.0",
  "summary": "2 parts on one plate, spacing and volume pass",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `ready` | True | 0 |
| `min_gap_mm` | 5.0 | 1e-06 |
| `min_edge_mm` | 15.0 | 1e-06 |

## Verification

- [`tests/ops/print/test_plate.py::test_manual_plate`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_plate.py)
- [`tests/ops/print/test_plate.py::test_auto_turn_and_face_down`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_plate.py)
- [`tests/ops/print/test_plate.py::test_actual_footprints`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_plate.py)

[Related operations](../capabilities.md#print) · [Agent guide](../agent-guide.md) · `cadforai describe print.plate --format json`
