# scan.register

Register a point cloud to a model with a rigid transform (initial alignment, then ICP).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `cloud` | `CloudIn` | required | the scanned points. |
| `model` | `SolidIn` | required | the reference model. |
| `init` | `pca\|none` | `"pca"` | pca aligns principal axes first; none starts from the identity. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `rms_mm` | mm | scalar | rms distance of the moved points to the model surface |
| `transform` | factor | list | 4 x 4 rigid transform cloud -> model (translation column in mm) |

## Interpretation

Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

the cloud is the box surface moved rigidly by (1, 2, 3) mm and 5 deg about z: exact, rms 0

```json
{
  "expect": {
    "rms_mm": [
      0.0,
      1e-06
    ]
  },
  "params": {
    "cloud": "fixture:box_cloud:dx_mm=1,dy_mm=2,dz_mm=3,rz_deg=5",
    "init": "pca",
    "model": "fixture:box:x_mm=20,y_mm=10,z_mm=5"
  }
}
```

[Related operations](../capabilities.md#scan) · [Agent guide](../agent-guide.md) · `cadforai describe scan.register --format json`
