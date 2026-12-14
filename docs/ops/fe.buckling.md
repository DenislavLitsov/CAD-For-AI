# fe.buckling

Linear buckling load factors of a fixed, loaded solid (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid. |
| `material` | `ProfileRef` | required | material profile (e_mpa, poisson_ratio). |
| `fixtures` | `list[str]` | required | faces held fixed. |
| `loads` | `list[dict]` | required | the reference load pattern, as fe.voxel_static. |
| `n` | `int` | `1` | number of buckling modes. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `load_factors` | factor | list | critical load / applied load of the first n modes |
| `critical_load_n` | n | scalar | smallest critical load (first factor x applied load) |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

pi^2 E I / (2 L)^2: d20 x 500 fixed-free = pinned d20 x 1000 column, E 210 GPa, I = pi 20^4 / 64

```json
{
  "expect": {
    "critical_load_n": [
      16278.0,
      0.05
    ]
  },
  "params": {
    "fixtures": [
      "cylinder.bottom"
    ],
    "loads": [
      {
        "at": "cylinder.top",
        "force_n": [
          0,
          0,
          -1
        ]
      }
    ],
    "material": "material:steel_generic",
    "model": "fixture:cylinder:r_mm=10,h_mm=500,segments=128"
  }
}
```

[Related operations](../capabilities.md#fe) · [Agent guide](../agent-guide.md) · `cadforai describe fe.buckling --format json`
