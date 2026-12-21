# check.weld

Weld preparation check: root gaps of the listed welds and torch access.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the weldment (its parts as bodies). |
| `welds` | `list[dict]` | required | one dict per weld: a and b (the faces it joins) and type (fillet, butt, ...). |
| `max_gap_mm` | `float mm >=0` | `1.0` | the largest root gap allowed. |
| `torch_d_mm` | `float mm >=0` | `6` | screening diameter of the nozzle. Zero tests a centre ray. |
| `stand_off_mm` | `float mm >0` | `10` | distance from seam to nozzle plane. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `seams` | table | table | face pair, type, gap, access, sampling, location and direction |
| `gap_max_mm` | mm | scalar | largest root gap of the welds |
| `access_ok` | bool | scalar | every weld can be reached by the torch |

## Interpretation

Choose opposed flat root faces. Types fillet and lap use a 45 degree approach. Butt uses a lateral approach.
Set side to either, both, first or last. Straight seam samples check the torch cone and nozzle rays.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PROFILE_INVALID`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`, `E_TOO_LARGE`, `W_LOW_RESOLUTION`, `W_ESTIMATE`, `WELD_GAP`, `WELD_ACCESS`.

## Example 1

a T-joint with a 1.5 mm root gap: measured gap 1.500 > the 1.0 mm rule (verdict fail)

Pass this object to the MCP tool `cad_call`. For `cadforai check.weld --json -` send just `params` on stdin.

```json
{
  "op": "check.weld",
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

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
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
        "weld.gap_max_mm",
        "fail",
        1.5,
        1,
        -0.5
      ],
      [
        "weld.access_ok",
        "pass",
        true,
        true,
        null
      ]
    ]
  },
  "data": {
    "access_ok": true,
    "gap_max_mm": 1.5,
    "seams": {
      "cols": [
        "index",
        "a",
        "b",
        "type",
        "gap_mm",
        "access_ok",
        "samples",
        "at_mm",
        "approach"
      ],
      "rows": [
        [
          0,
          "base.top",
          "web.bottom",
          "fillet",
          1.5,
          true,
          80,
          [
            -2.5,
            20,
            5.75
          ],
          [
            -0.7071,
            0,
            0.7071
          ]
        ]
      ]
    }
  },
  "findings": {
    "n": 1,
    "top": [
      {
        "at": [
          -2.5,
          20,
          5.75
        ],
        "code": "WELD_GAP",
        "hint": "Close the root gap or review the joint preparation.",
        "limit": 1,
        "ref": "base.top",
        "sev": "fail",
        "size": 0.5,
        "unit": "mm",
        "value": 1.5
      }
    ]
  },
  "method": "sampled",
  "ok": true,
  "op": "check.weld@1.0.0",
  "summary": "1 welds, maximum gap 1.5 mm, torch access True",
  "verdict": "fail"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `gap_max_mm` | 1.5 | 1.5e-06 |
| `access_ok` | True | 0 |

## Verification

- [`tests/ops/check/test_processes.py::test_weld`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)
- [`tests/ops/check/test_processes.py::test_invalid_process`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.weld --format json`
