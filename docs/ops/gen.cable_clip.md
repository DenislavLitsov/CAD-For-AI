# gen.cable_clip

A snap-in clip that holds a round cable.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `cable_d_mm` | `float mm >0` | required | cable diameter. |
| `wall_mm` | `float mm >0` | `1.5` | wall thickness of the ring. |
| `width_mm` | `float mm >0` | `8` | width along the cable. |
| `clearance_mm` | `float mm >=0` | `0.2` | radial room round the cable. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `inner_d_mm` | mm | scalar | inner diameter of the clip |
| `volume_mm3` | mm3 | scalar | volume of the clip |
| `opening_mm` | mm | scalar | minimum opening between the lips |
| `mount_d_mm` | mm | scalar | mounting bore diameter |
| `mount_center_mm` | mm | vec3 | mounting bore centre at the bottom of the foot |

## Interpretation

A C-shaped ring with tapered lips and a mounting foot. Check cable retention and flexibility in your material.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_GEOM_OP_FAILED`.

## Example 1

inner diameter = cable d + 2 clearance = 6 + 2 x 0.2 = 6.400

Pass this object to the MCP tool `cad_call`. For `cadforai gen.cable_clip --json -` send just `params` on stdin.

```json
{
  "op": "gen.cable_clip",
  "params": {
    "cable_d_mm": 6,
    "clearance_mm": 0.2
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
  },
  "data": {
    "inner_d_mm": 6.4,
    "mount_center_mm": [
      8.1,
      0,
      0
    ],
    "mount_d_mm": 3.4,
    "opening_mm": 4.8,
    "volume_mm3": 356.23
  },
  "method": "exact_mesh",
  "models": {
    "out": "cable_clip1@v1"
  },
  "ok": true,
  "op": "gen.cable_clip@1.0.0",
  "summary": "inner_d_mm 6.4, volume_mm3 356.23, opening_mm 4.8"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `inner_d_mm` | 6.4 | 6.400000000000001e-09 |

## Verification

- [`tests/ops/gen/test_accessories.py::test_clip`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_accessories.py)
- [`tests/ops/gen/test_accessories.py::test_invalid_sizes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_accessories.py)

[Related operations](../capabilities.md#gen) · [Agent guide](../agent-guide.md) · `cadforai describe gen.cable_clip --format json`
