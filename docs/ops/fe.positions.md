# fe.positions

Static FE of an assembly part at each pose of a joint.

**Stable** · version 1.0.0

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
| `voxel_mm` | `float mm >0 \| None` | `null` | part grid spacing. Defaults to one quarter of the thinnest wall. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `voxel_mm` | mm | scalar | part frame voxel edge |
| `max_disp_mm` | mm | scalar | largest displacement over the requested poses |
| `part_name` | str | scalar | loaded component |
| `evaluated` | count | scalar | number of completed pose solves |
| `min_safety_factor` | factor | scalar | smallest safety factor over the poses |
| `at_deg` | deg | scalar | joint angle of the smallest safety factor |
| `rows` | table | table | angle_deg, max_disp_mm, safety_factor, max_von_mises_mpa and verdict per pose |

## Interpretation

Runs fe.voxel_static on one part in its own frame, transforming world forces at every pose.
The verdict is the worst of all poses.
Supports move with the part. Contact and joint reactions are excluded. Compare voxel sizes.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PARAM_MISSING`, `E_PROFILE_INVALID`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_MODEL_INVALID`, `E_TOO_LARGE`, `E_DEP_MISSING`, `E_UNIT_DIMENSION`, `W_ESTIMATE`.

## Example 1

the beam's root face held at each pose (the part solved alone): square section, I = 10^4/12 about every axis, so F L^3 / (3 E I) = 2.000 mm at every pose (asa E 2000)

Pass this object to the MCP tool `cad_call`. For `cadforai fe.positions --json -` send just `params` on stdin.

```json
{
  "op": "fe.positions",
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

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "stress_rel": 0.5,
    "voxel_mm": 2.5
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
        "fe.safety_factor",
        "pass",
        6.14049,
        1,
        5.14049
      ]
    ]
  },
  "data": {
    "at_deg": 60,
    "evaluated": 4,
    "max_disp_mm": 2,
    "min_safety_factor": 6.14,
    "part_name": "beam",
    "rows": {
      "cols": [
        "angle_deg",
        "max_disp_mm",
        "safety_factor",
        "max_von_mises_mpa",
        "verdict"
      ],
      "rows": [
        [
          0,
          1.995,
          7.973,
          5.644,
          "pass"
        ],
        [
          30,
          2,
          6.14,
          7.328,
          "pass"
        ],
        [
          60,
          2,
          6.14,
          7.328,
          "pass"
        ],
        [
          90,
          1.995,
          7.844,
          5.644,
          "pass"
        ]
      ]
    },
    "voxel_mm": 2.5
  },
  "method": "voxel_sweep",
  "ok": true,
  "op": "fe.positions@1.0.0",
  "summary": "PASS SF 6.14 at 60 deg; max disp 2 mm; 4 positions (low resolution, estimate)",
  "verdict": "pass",
  "warn": [
    {
      "code": "W_LOW_RESOLUTION",
      "msg": "the peak at box.bottom sits at a support: singular, it grows as voxel_mm shrinks (stress_rel 0.5); compare variants at one voxel_mm"
    },
    {
      "code": "W_ESTIMATE",
      "msg": "voxel FE: compare variants; material spread 0.3; model z taken as the print direction (interlayer term)"
    },
    {
      "code": "W_LOW_RESOLUTION",
      "msg": "the peak at box.top sits at a support: singular, it grows as voxel_mm shrinks (stress_rel 0.5); compare variants at one voxel_mm"
    },
    {
      "code": "W_LOW_RESOLUTION",
      "msg": "the peak at box.side[-x] sits at a support: singular, it grows as voxel_mm shrinks (stress_rel 0.5); compare variants at one voxel_mm"
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `rows[0].max_disp_mm` | 2.0 | 0.06 |
| `rows[3].max_disp_mm` | 2.0 | 0.06 |

## Verification

- [`tests/ops/fe/test_continuum.py::test_positions`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)
- [`tests/ops/fe/test_continuum.py::test_positions_takes_the_worst_verdict_of_all_poses`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)
- [`tests/ops/fe/test_continuum.py::test_input_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)

[Related operations](../capabilities.md#fe) · [Agent guide](../agent-guide.md) · `cadforai describe fe.positions --format json`
