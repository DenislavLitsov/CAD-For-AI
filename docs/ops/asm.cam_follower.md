# asm.cam_follower

Sample lift and pressure angle over one revolution of a cam.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `cam` | `ModelRef` | required | cam turning about the origin, with the follower on the +x side for a +z axis. |
| `follower` | `flat\|roller\|knife` | required | style of the translating follower. |
| `axis` | `Dir3` | `"+z"` | rotation axis through the origin. |
| `steps` | `int` | `360` | number of equal angular steps starting at the home position. |
| `roller_r_mm` | `float mm >0 \| None` | `null` | roller radius for roller followers, default 1 mm. |
| `fit_circle` | `bool` | `true` | interpret a regular rim of at least 32 edges as circular. False keeps every facet. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `lift_max_mm` | mm | scalar | maximum lift from the lowest follower position |
| `lift` | table | table | angle_deg and lift_mm starting at zero degrees |
| `max_pressure_angle_deg` | deg | scalar | largest absolute pressure angle |
| `roller_r_mm` | mm | scalar | roller radius, zero for flat and knife followers |
| `step_deg` | deg | scalar | rotation between samples |
| `profile_method` | enum | scalar | regular_circle or projected_edges |

## Interpretation

Projects the tessellation onto the axis-normal plane. Lift is relative to the sampled minimum.
A flat follower spans the cam. A roller follows the outer offset envelope.
Peaks between samples can be missed. Pressure at a sharp tip uses the least inclined touching edge.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_KERNEL_MISMATCH`.

## Example 1

flat follower at +x, eccentricity 5 mm, lift = 5 (1 - cos theta) reaches 10 mm at 180 deg

Pass this object to the MCP tool `cad_call`. For `cadforai asm.cam_follower --json -` send just `params` on stdin.

```json
{
  "op": "asm.cam_follower",
  "params": {
    "cam": "fixture:asm_eccentric_cam",
    "follower": "flat"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_deg": 0.5
  },
  "data": {
    "lift": {
      "cols": [
        "angle_deg",
        "lift_mm",
        "pressure_angle_deg"
      ],
      "rows": [
        [
          0,
          0,
          0
        ],
        [
          1,
          0.0007615,
          0
        ],
        [
          2,
          0.003046,
          0
        ],
        [
          3,
          0.006852,
          0
        ],
        [
          4,
          0.01218,
          0
        ],
        [
          5,
          0.01903,
          0
        ],
        [
          6,
          0.02739,
          0
        ],
        [
          7,
          0.03727,
          0
        ],
        [
          8,
          0.04866,
          0
        ],
        [
          9,
          0.06156,
          0
        ],
        [
          10,
          0.07596,
          0
        ],
        [
          11,
          0.09186,
          0
        ]
      ]
    },
    "lift_max_mm": 10,
    "max_pressure_angle_deg": 0,
    "profile_method": "regular_circle",
    "roller_r_mm": 0,
    "step_deg": 1
  },
  "method": "sampled",
  "ok": true,
  "op": "asm.cam_follower@1.0.0",
  "summary": "lift_max_mm 10, max_pressure_angle_deg 0, roller_r_mm 0",
  "truncated": {
    "data.lift": [
      12,
      360
    ]
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `lift_max_mm` | 10 | 9.999999999999999e-06 |
| `lift[180].angle_deg` | 180 | 0.00017999999999999998 |
| `lift[180].lift_mm` | 10 | 9.999999999999999e-06 |

## Verification

- [`tests/ops/asm/test_mechanisms.py::test_cam`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_mechanisms.py)
- [`tests/ops/asm/test_mechanisms.py::test_cam_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/asm/test_mechanisms.py)

[Related operations](../capabilities.md#asm) · [Agent guide](../agent-guide.md) · `cadforai describe asm.cam_follower --format json`
