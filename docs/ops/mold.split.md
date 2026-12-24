# mold.split

Split a mould block into core and cavity around a part along the pull direction.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `pull` | `Dir3` | `"+z"` | mould opening direction. |
| `parting_mm` | `auto \| float mm` | `"auto"` | height of a flat parting plane along pull, or auto (the largest silhouette). |
| `margin_mm` | `float mm >0` | `5` | extra stock around every side. |
| `release_samples` | `int` | `12` | number of sampled shifts across the part height. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `release_step_mm` | mm | scalar | spacing between opening samples |
| `pull` | factor | vec3 | normalized pull direction |
| `parting_mm` | mm | scalar | position along the opening axis from the world origin |
| `area_mm2` | mm2 | scalar | section area at parting |
| `section_search` | str | scalar | given, piecewise or sampled |
| `peak_overlap_mm3` | mm3 | scalar | largest sampled overlap while opening |
| `pieces` | count | scalar | number of connected mold pieces |
| `opening` | table | table | sampled travel and remaining volume of interference per half |
| `impression_mm3` | mm3 | scalar | volume the core and cavity enclose together (the part) |

## Interpretation

Outputs core on the negative side of the plane and cavity on the positive side in model coordinates.
The automatic plane maximizes section area, using a height grid for dense parts. Inspect section_search.
The sampled opening check can miss collisions between steps. No shrinkage, gate or tool clearance is added.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`, `E_KERNEL_MISMATCH`, `W_ESTIMATE`.

## Example 1

the impression of core and cavity is the part: 20 x 20 x 10 = 4000 mm3

Pass this object to the MCP tool `cad_call`. For `cadforai mold.split --json -` send just `params` on stdin.

```json
{
  "op": "mold.split",
  "params": {
    "model": "fixture:box:x_mm=20,y_mm=20,z_mm=10",
    "parting_mm": "auto",
    "pull": "+z"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm3": 4.000000000000001e-06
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
        "mold.peak_overlap_mm3",
        "pass",
        0,
        0,
        0
      ],
      [
        "mold.pieces",
        "pass",
        2,
        2,
        0
      ]
    ]
  },
  "data": {
    "area_mm2": 400,
    "impression_mm3": 4000,
    "opening": {
      "cols": [
        "travel_mm",
        "core_overlap_mm3",
        "cavity_overlap_mm3"
      ],
      "rows": [
        [
          0.8333,
          0,
          0
        ],
        [
          1.667,
          0,
          0
        ],
        [
          2.5,
          0,
          0
        ],
        [
          3.333,
          0,
          0
        ],
        [
          4.167,
          0,
          0
        ],
        [
          5,
          0,
          0
        ],
        [
          5.833,
          0,
          0
        ],
        [
          6.667,
          0,
          0
        ],
        [
          7.5,
          0,
          0
        ],
        [
          8.333,
          0,
          0
        ],
        [
          9.167,
          0,
          0
        ],
        [
          10,
          0,
          0
        ]
      ]
    },
    "parting_mm": 5,
    "peak_overlap_mm3": 0,
    "pieces": 2,
    "pull": [
      0,
      0,
      1
    ],
    "release_step_mm": 0.8333,
    "section_search": "piecewise"
  },
  "method": "sampled",
  "models": {
    "cavity": "box-cavity@v1",
    "core": "box-core@v1"
  },
  "ok": true,
  "op": "mold.split@1.0.0",
  "summary": "impression 4000 mm3, parting 5 mm, peak sampled overlap 0 mm3",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `impression_mm3` | 4000.0 | 0.004 |

## Verification

- [`tests/ops/mold/test_split.py::test_two_halves`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mold/test_split.py)
- [`tests/ops/mold/test_split.py::test_locked`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mold/test_split.py)

[Related operations](../capabilities.md#mold) · [Agent guide](../agent-guide.md) · `cadforai describe mold.split --format json`
