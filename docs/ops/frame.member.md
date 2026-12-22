# frame.member

A structural member swept along a path, with its mass and end cut angles.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path_mm` | `list[tuple[float, float, float]]` | required | polyline of the member's axis. |
| `profile` | `str` | required | section designation, e.g. square_tube_20x20x2 (outer x outer x wall, mm). |
| `material` | `ProfileRef` | required | material profile (density_g_cm3). |
| `roll_deg` | `float deg` | `0` | rotate the initial cross-section about the positive tangent. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | analytic stock area |
| `volume_mm3` | mm3 | scalar | volume of the finished member |
| `cuts` | table | table | segment spans and the two miter angles |
| `length_mm` | mm | scalar | length along the path |
| `mass_g` | g | scalar | member mass |
| `cut_angles_deg` | deg | list | mitre angle at each end |

## Interpretation

The path follows the section centroid. Cut angles are deviations from a square cut at both ends of each segment.
Mass uses the exact swept volume. Check interference and fabrication allowances separately.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_PATH_OUTSIDE`, `E_PROFILE_INVALID`, `E_MODEL_LOAD`, `W_ESTIMATE`.

## Example 1

1000 mm of a 20 x 20 x 2 square tube in steel: (400 - 256) mm2 x 1000 mm x 7.85 g/cm3

Pass this object to the MCP tool `cad_call`. For `cadforai frame.member --json -` send just `params` on stdin.

```json
{
  "op": "frame.member",
  "params": {
    "material": "material:steel_generic",
    "path_mm": [
      [
        0,
        0,
        0
      ],
      [
        1000,
        0,
        0
      ]
    ],
    "profile": "square_tube_20x20x2"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-07
  },
  "data": {
    "area_mm2": 144,
    "cut_angles_deg": [
      0,
      0
    ],
    "cuts": {
      "cols": [
        "segment",
        "length_mm",
        "start_deg",
        "end_deg"
      ],
      "rows": [
        [
          0,
          1000,
          0,
          0
        ]
      ]
    },
    "length_mm": 1000,
    "mass_g": 1130.4,
    "volume_mm3": 144000
  },
  "method": "exact_brep",
  "models": {
    "out": "member1@v1"
  },
  "ok": true,
  "op": "frame.member@1.0.0",
  "summary": "length_mm 1000, mass_g 1130.4, area_mm2 144"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `length_mm` | 1000.0 | 1.0000000000000002e-06 |
| `mass_g` | 1130.4 | 0.0011304 |

## Verification

- [`tests/ops/frame/test_member.py::test_member`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/frame/test_member.py)
- [`tests/ops/frame/test_member.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/frame/test_member.py)

[Related operations](../capabilities.md#frame) · [Agent guide](../agent-guide.md) · `cadforai describe frame.member --format json`
