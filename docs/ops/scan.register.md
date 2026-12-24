# scan.register

Register a point cloud to a model with a rigid transform (initial alignment, then ICP).

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep, pointcloud.
Output model kind is `pointcloud`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `cloud` | `CloudIn` | required | the scanned points. |
| `model` | `SolidIn` | required | the reference model. |
| `init` | `pca\|none` | `"pca"` | pca aligns principal axes first; none starts from the identity. |
| `max_iterations` | `int` | `120` | ICP iterations from 1 to 200. |
| `tol_mm` | `float mm >0` | `1e-07` | maximum point movement at convergence. |
| `trim_ratio` | `float ratio` | `0.0` | fraction of distant points to discard from fitting, less than 0.5. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `points` | count | scalar | points evaluated |
| `fit_points` | count | scalar | points retained per iteration |
| `converged` | bool | scalar | iteration movement reached tolerance |
| `iterations` | count | scalar | accepted steps |
| `initial_choices` | count | scalar | equally scoring PCA starts |
| `p95_mm` | mm | scalar | 95th percentile residual |
| `max_mm` | mm | scalar | maximum point-to-surface distance |
| `inlier_rms_mm` | mm | scalar | RMS after trimming |
| `history` | table | table | iteration, retained RMS before step and maximum movement |
| `rms_mm` | mm | scalar | rms distance of the moved points to the model surface |
| `transform` | factor | list | 4 x 4 rigid transform cloud -> model (translation column in mm) |

## Interpretation

Outputs the aligned cloud and files.residuals for all points. ICP fits up to 10,000 points after optional trimming.
Check convergence and equally scoring initial choices. Symmetric shapes cannot identify a unique pose.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_MODEL_INVALID`, `E_GEOM_OP_FAILED`, `E_KERNEL_MISMATCH`, `E_TOO_LARGE`, `W_ESTIMATE`.

## Example 1

the cloud is the box surface moved rigidly by (1, 2, 3) mm and 5 deg about z: exact, rms 0

Pass this object to the MCP tool `cad_call`. For `cadforai scan.register --json -` send just `params` on stdin.

```json
{
  "op": "scan.register",
  "params": {
    "cloud": "fixture:box_cloud:dx_mm=1,dy_mm=2,dz_mm=3,rz_deg=5",
    "init": "pca",
    "model": "fixture:box:x_mm=20,y_mm=10,z_mm=5"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-07
  },
  "data": {
    "converged": true,
    "fit_points": 702,
    "history": {
      "cols": [
        "iteration",
        "before_rms_mm",
        "max_step_mm"
      ],
      "rows": [
        [
          1,
          0,
          0
        ]
      ]
    },
    "initial_choices": 4,
    "inlier_rms_mm": 0,
    "iterations": 1,
    "max_mm": 0,
    "p95_mm": 0,
    "points": 702,
    "rms_mm": 0,
    "transform": [
      [
        0.996194698,
        0.087155743,
        0,
        -1.170506184
      ],
      [
        -0.087155743,
        0.996194698,
        0,
        -1.905233653
      ],
      [
        0,
        0,
        1,
        -3
      ],
      [
        0,
        0,
        0,
        1
      ]
    ]
  },
  "files": {
    "residuals": ".cadforai/out/r-<id>-residuals.npz"
  },
  "method": "sampled",
  "models": {
    "out": "box-register@v1"
  },
  "ok": true,
  "op": "scan.register@1.0.0",
  "summary": "702 points, RMS 0.000000 mm, 1 iterations (estimate)",
  "verdict": "warn",
  "warn": [
    {
      "code": "W_ESTIMATE",
      "msg": "Several principal-axis poses fit equally well. The smallest rotation was selected. Check orientation against a datum."
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `rms_mm` | 0.0 | 1e-06 |

## Verification

- [`tests/ops/scan/test_registration.py::test_moved_cloud`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/scan/test_registration.py)
- [`tests/ops/scan/test_registration.py::test_identity`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/scan/test_registration.py)

[Related operations](../capabilities.md#scan) · [Agent guide](../agent-guide.md) · `cadforai describe scan.register --format json`
