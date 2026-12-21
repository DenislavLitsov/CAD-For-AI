# opt.topology

Topology optimisation of a design space under loads at a target volume ratio.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the design space. |
| `fixtures` | `list[str]` | required | faces held fixed (selectors). |
| `loads` | `list[dict]` | required | loads as {"faces": selector, "force_n": [x, y, z]}. |
| `volume_ratio` | `float ratio` | required | target volume over the design space volume. |
| `material` | `ProfileRef` | required | material profile (e_mpa, poisson_ratio). |
| `voxel_mm` | `float mm >0 \| None` | `null` | edge of the design cells. Default uses the part size. |
| `iterations` | `int` | `70` | maximum density updates. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `initial_compliance_j` | j | scalar | compliance of the unsimplified solid |
| `voxel_mm` | mm | scalar | cell size |
| `kept_cells` | count | scalar | retained cells |
| `cells` | count | scalar | design space cells |
| `preserved_cells` | count | scalar | frozen load and fixture cells |
| `selected_iteration` | count | scalar | density update with the stiffest verified projection |
| `iterations` | count | scalar | density iterations run |
| `history` | table | table | iteration, relaxed compliance, volume share and largest update |
| `target_ratio` | ratio | scalar | requested material fraction |
| `converged` | bool | scalar | whether the density change reached tolerance |
| `volume_ratio` | ratio | scalar | volume of the result over the design space |
| `compliance_j` | j | scalar | compliance (work of the loads) of the result |

## Interpretation

A filtered density solve proposes a connected voxel design with retained fixture and load cells.
Compliance is re-solved after conversion to solid cells. Recheck the exported shape on a finer grid.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PARAM_MISSING`, `E_PROFILE_INVALID`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_MODEL_INVALID`, `W_ESTIMATE`.

## Example 1

a cantilever block optimised at volume ratio 0.4 meets the volume constraint: 0.4 +- 1 %

Pass this object to the MCP tool `cad_call`. For `cadforai opt.topology --json -` send just `params` on stdin.

```json
{
  "op": "opt.topology",
  "params": {
    "fixtures": [
      "faces(min=x)"
    ],
    "loads": [
      {
        "faces": "faces(max=x)",
        "force_n": [
          0,
          0,
          -100
        ]
      }
    ],
    "material": "material:steel_generic",
    "model": "fixture:box:x_mm=100,y_mm=20,z_mm=10",
    "volume_ratio": 0.4
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "voxel_mm": 2.5
  },
  "data": {
    "cells": 1280,
    "compliance_j": 0.017,
    "converged": true,
    "history": {
      "cols": [
        "iteration",
        "compliance_j",
        "density_ratio",
        "max_change"
      ],
      "rows": [
        [
          1,
          0.176,
          0.4,
          0.2
        ],
        [
          2,
          0.091,
          0.4,
          0.2
        ],
        [
          3,
          0.059,
          0.4,
          0.1989
        ],
        [
          4,
          0.051,
          0.4,
          0.1703
        ],
        [
          5,
          0.049,
          0.4,
          0.1637
        ],
        [
          6,
          0.048,
          0.4,
          0.2
        ],
        [
          7,
          0.047,
          0.4,
          0.1669
        ],
        [
          8,
          0.044,
          0.4,
          0.2
        ],
        [
          9,
          0.041,
          0.4,
          0.1835
        ],
        [
          10,
          0.037,
          0.4,
          0.2
        ],
        [
          11,
          0.033,
          0.4,
          0.2
        ],
        [
          12,
          0.029,
          0.4,
          0.2
        ],
        [
          13,
          0.026,
          0.4,
          0.2
        ],
        [
          14,
          0.024,
          0.4,
          0.1581
        ],
        [
          15,
          0.023,
          0.4,
          0.1445
        ],
        [
          16,
          0.023,
          0.4,
          0.1086
        ],
        [
          17,
          0.022,
          0.4,
          0.08537
        ],
        [
          18,
          0.022,
          0.4,
          0.0675
        ],
        [
          19,
          0.022,
          0.4,
          0.06157
        ],
        [
          20,
          0.022,
          0.4,
          0.05823
        ],
        [
          21,
          0.022,
          0.4,
          0.05993
        ],
        [
          22,
          0.022,
          0.4,
          0.06203
        ],
        [
          23,
          0.022,
          0.4,
          0.06021
        ],
        [
          24,
          0.022,
          0.4,
          0.06469
        ],
        [
          25,
          0.022,
          0.4,
          0.06412
        ],
        [
          26,
          0.022,
          0.4,
          0.06897
        ],
        [
          27,
          0.022,
          0.4,
          0.07064
        ],
        [
          28,
          0.021,
          0.4,
          0.07094
        ],
        [
          29,
          0.021,
          0.4,
          0.07078
        ],
        [
          30,
          0.021,
          0.4,
          0.06935
        ],
        [
          31,
          0.021,
          0.4,
          0.06991
        ],
        [
          32,
          0.021,
          0.4,
          0.07115
        ],
        [
          33,
          0.021,
          0.4,
          0.06953
        ],
        [
          34,
          0.021,
          0.4,
          0.06977
        ],
        [
          35,
          0.021,
          0.4,
          0.06903
        ],
        [
          36,
          0.021,
          0.4,
          0.06755
        ],
        [
          37,
          0.021,
          0.4,
          0.0679
        ],
        [
          38,
          0.021,
          0.4,
          0.06617
        ],
        [
          39,
          0.021,
          0.4,
          0.06662
        ],
        [
          40,
          0.021,
          0.4,
          0.06526
        ],
        [
          41,
          0.021,
          0.4,
          0.06557
        ],
        [
          42,
          0.021,
          0.4,
          0.0646
        ],
        [
          43,
          0.021,
          0.4,
          0.06491
        ],
        [
          44,
          0.021,
          0.4,
          0.06551
        ],
        [
          45,
          0.021,
          0.4,
          0.06603
        ],
        [
          46,
          0.021,
          0.4,
          0.06758
        ],
        [
          47,
          0.021,
          0.4,
          0.07094
        ],
        [
          48,
          0.021,
          0.4,
          0.07565
        ],
        [
          49,
          0.021,
          0.4,
          0.08349
        ],
        [
          50,
          0.02,
          0.4,
          0.09284
        ],
        [
          51,
          0.02,
          0.4,
          0.103
        ],
        [
          52,
          0.02,
          0.4,
          0.06917
        ],
        [
          53,
          0.02,
          0.4,
          0.06198
        ],
        [
          54,
          0.02,
          0.4,
          0.04987
        ],
        [
          55,
          0.02,
          0.4,
          0.04061
        ],
        [
          56,
          0.02,
          0.4,
          0.03446
        ],
        [
          57,
          0.02,
          0.4,
          0.02918
        ],
        [
          58,
          0.02,
          0.4,
          0.02481
        ],
        [
          59,
          0.02,
          0.4,
          0.02119
        ],
        [
          60,
          0.02,
          0.4,
          0.01799
        ],
        [
          61,
          0.02,
          0.4,
          0.01516
        ],
        [
          62,
          0.02,
          0.4,
          0.01271
        ],
        [
          63,
          0.02,
          0.4,
          0.0106
        ],
        [
          64,
          0.02,
          0.4,
          0.008816
        ]
      ]
    },
    "initial_compliance_j": 0.009,
    "iterations": 64,
    "kept_cells": 512,
    "preserved_cells": 64,
    "selected_iteration": 40,
    "target_ratio": 0.4,
    "volume_ratio": 0.4,
    "voxel_mm": 2.5
  },
  "files": {
    "distribution": ".cadforai/out/r-<id>-distribution.npz"
  },
  "method": "simp",
  "models": {
    "out": "box@v1"
  },
  "ok": true,
  "op": "opt.topology@1.0.0",
  "summary": "volume_ratio 0.4, target_ratio 0.4, compliance_j 0.017"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_ratio` | 0.4 | 0.004 |

## Verification

- [`tests/ops/opt/test_topology.py::test_volume_budget`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/opt/test_topology.py)
- [`tests/ops/opt/test_topology.py::test_topology_inputs`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/opt/test_topology.py)

[Related operations](../capabilities.md#opt) · [Agent guide](../agent-guide.md) · `cadforai describe opt.topology --format json`
