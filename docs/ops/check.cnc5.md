# check.cnc5

5-axis milling access: surface no tool direction within tilt_max_deg reaches.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `machine` | `ProfileRef` | required | machine profile with 5 axes and its tools. |
| `tilt_max_deg` | `float deg` | `90` | the largest tilt of the tool from the machine's z axis. |
| `step_deg` | `float deg` | `15` | maximum tilt step and approximate sampling interval, 5 to 90 degrees. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `machine` | ref | scalar | evaluated machine |
| `samples` | count | scalar | number of surface samples |
| `directions` | count | scalar | number of tested directions |
| `machined_area_mm2` | mm2 | scalar | surface area excluding bounding stock planes |
| `boundary_area_mm2` | mm2 | scalar | sampled boundary area near access transitions |
| `tool_d_min_mm` | mm | scalar | smallest listed milling tool |
| `setups` | table | table | angles that expose additional surface in test order |
| `inaccessible_area_mm2` | mm2 | scalar | surface no tilted tool direction reaches |

## Interpretation

Tests line of sight along a cone of spindle directions. The original stock faces are excluded.
Check the sampled setups and boundary area. Holder, shank and finite cutter interference require separate verification.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PROFILE_INVALID`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`, `E_TOO_LARGE`, `W_LOW_RESOLUTION`, `W_ESTIMATE`, `CNC5_ACCESS`.

## Example 1

a T-slot has hidden faces from -z. A 90 degree tilt provides side access.

Pass this object to the MCP tool `cad_call`. For `cadforai check.cnc5 --json -` send just `params` on stdin.

```json
{
  "op": "check.cnc5",
  "params": {
    "machine": "machine:cnc_5axis_generic",
    "model": "fixture:t_slot",
    "tilt_max_deg": 90
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm2": 0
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
        "cnc5.inaccessible_area_mm2",
        "pass",
        0,
        0,
        0
      ]
    ]
  },
  "data": {
    "boundary_area_mm2": 0,
    "directions": 2,
    "inaccessible_area_mm2": 0,
    "machine": "machine:cnc_5axis_generic",
    "machined_area_mm2": 1760,
    "samples": 59332,
    "setups": {
      "cols": [
        "tilt_deg",
        "azimuth_deg",
        "newly_reached_mm2"
      ],
      "rows": [
        [
          0,
          0,
          637.576
        ],
        [
          90,
          0,
          1122.424
        ]
      ]
    },
    "tool_d_min_mm": 3
  },
  "method": "sampled",
  "ok": true,
  "op": "check.cnc5@1.0.0",
  "summary": "0 mm2 inaccessible, 2 sampled tool directions",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `inaccessible_area_mm2` | 0.0 | 0.0 |

## Verification

- [`tests/ops/check/test_processes.py::test_cnc5`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)
- [`tests/ops/check/test_processes.py::test_invalid_process`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/check/test_processes.py)

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.cnc5 --format json`
