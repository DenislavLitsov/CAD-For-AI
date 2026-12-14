# fe.positions

Static FE of an assembly part at each pose of a joint (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Accepted model kinds include asm.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `asm` | `AsmIn` | required | the assembly. |
| `joint` | `str` | required | the joint swept. |
| `range_deg` | `tuple[float, float] deg` | required | first and last joint angle. |
| `steps` | `int` | required | number of poses. |
| `material` | `ProfileRef` | required | material profile of the loaded part. |
| `fixtures` | `list[str]` | required | part-qualified faces held fixed (<part>/<selector>), on the loaded part. |
| `loads` | `list[dict]` | required | part-qualified loads on that part, as fe.voxel_static. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `min_safety_factor` | factor | scalar | smallest safety factor over the poses |
| `at_deg` | deg | scalar | joint angle of the smallest safety factor |
| `rows` | table | table | angle_deg, max_disp_mm, safety_factor per pose |

## Interpretation

Each pose runs fe.voxel_static on the posed part alone: hold it on its own faces (joints and contacts
between parts are not modelled).

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

the beam's root face held at each pose (the part solved alone): square section, I = 10^4/12 about every axis, so F L^3 / (3 E I) = 2.000 mm at every pose (asa E 2000)

```json
{
  "expect": {
    "rows[0][1]": [
      2.0,
      0.03
    ],
    "rows[3][1]": [
      2.0,
      0.03
    ]
  },
  "params": {
    "asm": "fixture:fe_spin_beam",
    "fixtures": [
      "beam/box.side[-x]"
    ],
    "joint": "spin",
    "loads": [
      {
        "at": "beam/box.side[+x]",
        "force_n": [
          0,
          0,
          -10
        ]
      }
    ],
    "material": "material:asa",
    "range_deg": [
      0,
      90
    ],
    "steps": 4
  }
}
```

[Related operations](../capabilities.md#fe) · [Agent guide](../agent-guide.md) · `cadforai describe fe.positions --format json`
