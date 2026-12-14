# sketch.create

Solve a constrained 2D sketch: entities, constraints, named dimensions.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `entities` | `list[dict]` | required | line p0 p1 \| arc c r a0_deg a1_deg (ccw) \| circle c r \| point p \| polyline pts closed; id e<k>. |
| `constraints` | `list[dict]` | `[]` | {type, refs [e0, e0.p1], value_mm\|value_deg}: coincident horizontal vertical parallel perpendicular tangent equal concentric symmetric midpoint fix distance angle radius diameter length on. |
| `dims` | `dict[str, float]` | `{}` | named values ("value_mm": "w"). |
| `plane` | `PlaneSpec` | `"xy"` | xy, yz, xz, plane:z=5 or <model>::plane(<face>) (origin: face centroid). |
| `require` | `any\|well` | `"any"` | well: E_SKETCH_UNDER if dof > 0. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `status` | enum | scalar | well \| under \| over (conflicts raise E_SKETCH_CONFLICT) |
| `dof` | count | scalar | degrees of freedom left: unknowns - rank(J) |
| `residual_mm` | mm | scalar | largest constraint residual after solving |
| `free` | ref | list | entities (or named points e0.p1, e2.r) that can still move |
| `redundant` | ref | list | constraint ids that repeat others (consistent) |
| `profiles` | count | scalar | closed profiles: outer loops with their holes |
| `area_mm2` | mm2 | scalar | area of the profiles (even-odd where outlines cross), exact |
| `perimeter_mm` | mm | scalar | length of every profile loop |
| `holes` | count | scalar | hole loops inside the profiles |

[Diagnostics](../errors.md) include `E_SKETCH_CONFLICT`, `E_SKETCH_UNDER`, `SKETCH_OPEN_END`, `SKETCH_BRANCH`, `SKETCH_SELF_INTERSECTION`.

## Example 1

a circle drawn at r 4, solved to r 5 about a fixed centre: 25 pi

Pass this object to the MCP tool `cad_call`. For `cadforai sketch.create --json -` send just `params` on stdin.

```json
{
  "op": "sketch.create",
  "params": {
    "constraints": [
      {
        "refs": [
          "e0"
        ],
        "type": "radius",
        "value_mm": 5
      },
      {
        "refs": [
          "e0.c"
        ],
        "type": "fix"
      }
    ],
    "entities": [
      {
        "c": [
          0,
          0
        ],
        "r": 4,
        "type": "circle"
      }
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
  },
  "data": {
    "area_mm2": 78.54,
    "dof": 0,
    "free": [],
    "holes": 0,
    "perimeter_mm": 31.416,
    "profiles": 1,
    "redundant": [],
    "residual_mm": 0,
    "status": "well"
  },
  "method": "analytic",
  "models": {
    "out": "create1@v1"
  },
  "ok": true,
  "op": "sketch.create@1.0.0",
  "summary": "well-constrained: dof 0; 1 profile(s), area 78.5398 mm2"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 78.5398 | 0.0001 |
| `dof` | 0 | 0 |

## Verification

- [`tests/ops/sketch/test_create.py::test_rect_well`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_create.py)
- [`tests/ops/sketch/test_create.py::test_rect_under`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_create.py)
- [`tests/ops/sketch/test_create.py::test_triangle_345`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_create.py)
- [`tests/ops/sketch/test_create.py::test_free_line`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_create.py)
- [`tests/ops/sketch/test_create.py::test_tangent_arc`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_create.py)
- [`tests/ops/sketch/test_create.py::test_conflict`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_create.py)

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.create --format json`
