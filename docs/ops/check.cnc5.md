# check.cnc5

5-axis milling access: surface no tool direction within tilt_max_deg reaches.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `machine` | `ProfileRef` | required | machine profile with 5 axes and its tools. |
| `tilt_max_deg` | `float deg` | `90` | the largest tilt of the tool from the machine's z axis. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `inaccessible_area_mm2` | mm2 | scalar | surface no tilted tool direction reaches |

## Interpretation

check.cnc's access rule over every tool direction within the tilt cone. Reserved contract: plugins
implement it.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a T-slot fails 3-axis access from -z (320 mm2); with 90 deg tilts side access reaches it

```json
{
  "expect": {
    "inaccessible_area_mm2": [
      0.0,
      0.0
    ]
  },
  "params": {
    "machine": "machine:cnc_5axis_generic",
    "model": "fixture:t_slot",
    "tilt_max_deg": 90
  }
}
```

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.cnc5 --format json`
