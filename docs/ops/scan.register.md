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
| `tol_mm` | `float mm >0` | `0.001` | the search stops when no point moves farther in two steps running. accuracy.abs_mm covers what was left to go. |
| `trim_ratio` | `float ratio` | `0.0` | fraction of distant points to discard from fitting, less than 0.5. |
| `max_rms_mm` | `float mm >0 \| None` | `null` | largest rms distance of all scan points that you accept. Without it there is no verdict. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the next version of cloud) |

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
| `size_ratio` | ratio | scalar | reach of the scan over the reach of the model, 1 for a complete scan |
| `history` | table | table | iteration, retained RMS before step and maximum movement |
| `rms_mm` | mm | scalar | rms distance of the moved points to the model surface |
| `transform` | factor | list | 4 x 4 rigid transform cloud -> model (translation column in mm) |

## Interpretation

Outputs the aligned cloud and files.residuals for all points. ICP fits up to 10,000 points after optional trimming.
Check convergence and equally scoring initial choices. Symmetric shapes cannot identify a unique pose, and
neither can a scan of one flat or round face, however small its distances are.
W_SCAN_MISMATCH means a wrong unit, another or mirrored part, or a wrong start pose. Small distances alone
prove neither unit nor side: a thin part fits nearly as well the other way round. The points at its details
are therefore also tried turned and mirrored, and the message gives the turn that fits better.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_MODEL_INVALID`, `E_GEOM_OP_FAILED`, `E_KERNEL_MISMATCH`, `E_TOO_LARGE`, `W_ESTIMATE`, `W_SCAN_MISMATCH`.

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
    "abs_mm": 1e-08,
    "before_rms_mm": 1e-08,
    "inlier_rms_mm": 1e-08,
    "max_mm": 1e-08,
    "max_step_mm": 1e-08,
    "p95_mm": 1e-08,
    "rms_mm": 1e-08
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
    "size_ratio": 1,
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
    "out": "box_cloud@v1"
  },
  "ok": true,
  "op": "scan.register@1.0.0",
  "summary": "702 points, RMS 0.000000 mm, 1 iterations (estimate)",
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

## Example 2

A scan that already lies near its place, judged against a limit.

Pass this object to the MCP tool `cad_call`. For `cadforai scan.register --json -` send just `params` on stdin.

```json
{
  "op": "scan.register",
  "params": {
    "cloud": "fixture:box_cloud:dz_mm=0.2",
    "init": "none",
    "max_rms_mm": 0.05,
    "model": "fixture:box:x_mm=20,y_mm=10,z_mm=5"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `rms_mm` | 0.0 | 0.001 |
| `size_ratio` | 1.0 | 1e-06 |

## Example 3

The same box in inches. Its points shrink onto one face and meet the limit. W_SCAN_MISMATCH and size_ratio show that the unit is wrong.

Pass this object to the MCP tool `cad_call`. For `cadforai scan.register --json -` send just `params` on stdin.

```json
{
  "op": "scan.register",
  "params": {
    "cloud": "fixture:box_cloud:x_mm=0.7874,y_mm=0.3937,z_mm=0.19685,step_mm=0.05",
    "init": "none",
    "max_rms_mm": 0.2,
    "model": "fixture:box:x_mm=20,y_mm=10,z_mm=5"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `size_ratio` | 0.03937 | 0.0001 |

## Verification

- [`tests/ops/scan/test_registration.py::test_moved_cloud`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/scan/test_registration.py)
- [`tests/ops/scan/test_registration.py::test_a_verdict_needs_a_limit_on_the_distances`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/scan/test_registration.py)
- [`tests/ops/scan/test_registration.py::test_a_scan_of_something_else_never_passes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/scan/test_registration.py)
- [`tests/ops/scan/test_registration.py::test_a_thin_sheet_in_the_wrong_place_is_named_with_the_way_back`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/scan/test_registration.py)
- [`tests/ops/scan/test_registration.py::test_the_mirror_image_of_a_thin_cover_is_named`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/scan/test_registration.py)
- [`tests/ops/scan/test_registration.py::test_a_flange_that_is_off_by_one_hole_is_named`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/scan/test_registration.py)
- [`tests/ops/scan/test_registration.py::test_a_closed_hole_is_not_taken_for_a_turned_sheet`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/scan/test_registration.py)
- [`tests/ops/scan/test_registration.py::test_the_accuracy_covers_what_is_left_to_go`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/scan/test_registration.py)
- [`tests/ops/scan/test_registration.py::test_identity`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/scan/test_registration.py)

[Related operations](../capabilities.md#scan) · [Agent guide](../agent-guide.md) · `cadforai describe scan.register --format json`
