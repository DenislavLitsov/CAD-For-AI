# route.pipe

A pipe along a polyline with circular bends at the corners.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `points_mm` | `list[tuple[float, float, float]]` | required | corner points of the route. |
| `od_mm` | `float mm >0` | required | outer diameter of the pipe. |
| `bend_r_mm` | `float mm >0` | required | centre-line radius of every bend. |
| `wall_mm` | `float mm >0 \| None` | `null` | wall thickness for a hollow route. |
| `tol_mm` | `float mm >0` | `0.03` | chord tolerance for the pipe surface. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `straight_mm` | mm | scalar | total remaining straight spans |
| `arcs` | table | table | corner, angle, setback, bend length and arc centre |
| `volume_mm3` | mm3 | scalar | tessellated part volume |
| `length_mm` | mm | scalar | centre-line length with the bends |
| `bends` | count | scalar | number of bends |
| `min_bend_ratio` | ratio | scalar | smallest bend radius over the outer diameter |

## Interpretation

The default solid represents the outside envelope. Provide wall_mm for a pipe with a through bore.
Corner setbacks are R tan(turn / 2). The reported centre length is analytic. The output mesh is checked for crossings.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_PATH_OUTSIDE`, `E_PROFILE_INVALID`, `E_MODEL_LOAD`, `W_ESTIMATE`.

## Example 1

an L route 100 + 100 with one 90 deg bend of r20: 200 - 2 x 20 + pi x 20 / 2

Pass this object to the MCP tool `cad_call`. For `cadforai route.pipe --json -` send just `params` on stdin.

```json
{
  "op": "route.pipe",
  "params": {
    "bend_r_mm": 20,
    "od_mm": 10,
    "points_mm": [
      [
        0,
        0,
        0
      ],
      [
        100,
        0,
        0
      ],
      [
        100,
        100,
        0
      ]
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.03,
    "length_mm": 1e-07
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
        "solid.valid",
        "pass",
        true,
        true,
        null
      ],
      [
        "solid.bodies",
        "pass",
        1,
        1,
        0
      ],
      [
        "solid.open_edges",
        "pass",
        0,
        0,
        0
      ],
      [
        "solid.nonmanifold_edges",
        "pass",
        0,
        0,
        0
      ],
      [
        "solid.duplicate_tris",
        "pass",
        0,
        0,
        0
      ],
      [
        "solid.self_intersections",
        "pass",
        0,
        0,
        0
      ],
      [
        "solid.slivers",
        "pass",
        0,
        0,
        0
      ],
      [
        "solid.degenerate_tris",
        "pass",
        0,
        0,
        0
      ]
    ]
  },
  "data": {
    "arcs": {
      "cols": [
        "corner",
        "angle_deg",
        "setback_mm",
        "length_mm",
        "center_mm"
      ],
      "rows": [
        [
          1,
          90,
          20,
          31.416,
          [
            80,
            20,
            0
          ]
        ]
      ]
    },
    "bends": 1,
    "length_mm": 191.416,
    "min_bend_ratio": 2,
    "straight_mm": 160,
    "volume_mm3": 14980.82
  },
  "method": "tess",
  "models": {
    "out": "pipe1@v1"
  },
  "ok": true,
  "op": "route.pipe@1.0.0",
  "summary": "PASS length 191.416 mm, 1 bend",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `length_mm` | 191.41592653589794 | 1.9141592653589794e-07 |
| `bends` | 1 | 0.0 |
| `min_bend_ratio` | 2.0 | 2e-09 |

## Verification

- [`tests/ops/route/test_pipe.py::test_pipe`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/route/test_pipe.py)
- [`tests/ops/route/test_pipe.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/route/test_pipe.py)

[Related operations](../capabilities.md#route) · [Agent guide](../agent-guide.md) · `cadforai describe route.pipe --format json`
