# arch.stair

A straight stair flight with equal risers no higher than a maximum.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `total_rise_mm` | `float mm >0` | required | floor-to-floor height. |
| `max_riser_mm` | `float mm >0` | required | largest allowed riser. |
| `tread_mm` | `float mm >0` | required | tread depth (going). |
| `width_mm` | `float mm >0` | required | stair width. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | solid stair volume |
| `risers` | count | scalar | number of risers |
| `riser_mm` | mm | scalar | height of each riser |
| `run_mm` | mm | scalar | horizontal length of the flight |

## Interpretation

The top tread is included. The solid rises along +X and spans +Y. Verify code and site conditions separately.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_KERNEL_MISMATCH`, `E_MODEL_INVALID`, `E_GEOM_OP_FAILED`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `W_ESTIMATE`, `W_NAMES_RESET`.

## Example 1

ceil(2800 / 180) = 16 risers of 2800 / 16 = 175 mm

Pass this object to the MCP tool `cad_call`. For `cadforai arch.stair --json -` send just `params` on stdin.

```json
{
  "op": "arch.stair",
  "params": {
    "max_riser_mm": 180,
    "total_rise_mm": 2800,
    "tread_mm": 280,
    "width_mm": 1000
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-08
  },
  "data": {
    "riser_mm": 175,
    "risers": 16,
    "run_mm": 4480,
    "volume_mm3": 6664000000
  },
  "method": "exact_brep",
  "models": {
    "out": "stair1@v1"
  },
  "ok": true,
  "op": "arch.stair@1.0.0",
  "summary": "risers 16, riser_mm 175, run_mm 4480"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `risers` | 16 | 0.0 |
| `riser_mm` | 175.0 | 1.7500000000000002e-07 |

## Verification

- [`tests/ops/arch/test_building.py::test_stair`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/arch/test_building.py)
- [`tests/ops/arch/test_building.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/arch/test_building.py)

[Related operations](../capabilities.md#arch) · [Agent guide](../agent-guide.md) · `cadforai describe arch.stair --format json`
