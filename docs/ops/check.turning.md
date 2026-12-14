# check.turning

Lathe check: is it a solid of revolution about the axis, its stock diameter, undercuts.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `axis` | `Dir3` | `"+z"` | the spindle axis. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `turnable` | bool | scalar | the part is a solid of revolution about the axis |
| `max_d_mm` | mm | scalar | largest diameter about the axis (the stock diameter) |
| `undercut_area_mm2` | mm2 | scalar | area a lathe tool cannot reach from outside |

## Interpretation

Compares the part with its revolved profile about the axis. Reserved contract: plugins implement it.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

the axisymmetric profile of d20 x 30 + d10 x 20 about z: turnable, max_d = 20

```json
{
  "expect": {
    "max_d_mm": [
      20.0,
      0.001
    ],
    "turnable": [
      1,
      0.0
    ],
    "undercut_area_mm2": [
      0.0,
      0.0
    ]
  },
  "params": {
    "axis": "+z",
    "model": "fixture:stepped_shaft"
  }
}
```

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.turning --format json`
