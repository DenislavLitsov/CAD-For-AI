# check.weld

Weld preparation check: root gaps of the listed welds and torch access.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the weldment (its parts as bodies). |
| `welds` | `list[dict]` | required | one dict per weld: a and b (the faces it joins) and type (fillet, butt, ...). |
| `max_gap_mm` | `float mm >=0` | `1.0` | the largest root gap allowed. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `gap_max_mm` | mm | scalar | largest root gap of the welds |
| `access_ok` | bool | scalar | every weld can be reached by the torch |

## Interpretation

The gap is the distance between a and b along the weld. Reserved contract: plugins implement it.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a T-joint with a 1.5 mm root gap: measured gap 1.500 > the 1.0 mm rule (verdict fail)

```json
{
  "expect": {
    "access_ok": [
      1,
      0.0
    ],
    "gap_max_mm": [
      1.5,
      1e-06
    ]
  },
  "params": {
    "max_gap_mm": 1.0,
    "model": "fixture:t_joint",
    "welds": [
      {
        "a": "base.top",
        "b": "web.bottom",
        "type": "fillet"
      }
    ]
  }
}
```

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.weld --format json`
