# arch.slab

A floor or roof slab from its plan outline.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `outline_mm` | `list[tuple[float, float]]` | required | plan outline (x, y), any orientation. |
| `thickness_mm` | `float mm >0` | required | slab thickness, downwards from the top. |
| `voids_mm` | `list[list[tuple[float, float]]] \| None` | `null` | closed interior outlines to exclude. |
| `top_z_mm` | `float mm` | `0.0` | elevation of the upper face. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `voids` | count | scalar | number of interior cutouts |
| `area_mm2` | mm2 | scalar | plan area of the slab |
| `volume_mm3` | mm3 | scalar | slab volume |

## Interpretation

Extrudes down from top_z_mm. Cutouts must be closed within the outline.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_KERNEL_MISMATCH`, `E_MODEL_INVALID`, `E_GEOM_OP_FAILED`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `W_ESTIMATE`, `W_NAMES_RESET`.

## Example 1

a 10 x 8 m slab 200 thick: 10000 x 8000 x 200 = 1.6e10 mm3

Pass this object to the MCP tool `cad_call`. For `cadforai arch.slab --json -` send just `params` on stdin.

```json
{
  "op": "arch.slab",
  "params": {
    "outline_mm": [
      [
        0,
        0
      ],
      [
        10000,
        0
      ],
      [
        10000,
        8000
      ],
      [
        0,
        8000
      ]
    ],
    "thickness_mm": 200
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
    "area_mm2": 80000000,
    "voids": 0,
    "volume_mm3": 16000000000
  },
  "method": "exact_brep",
  "models": {
    "out": "slab1@v1"
  },
  "ok": true,
  "op": "arch.slab@1.0.0",
  "summary": "area_mm2 80000000, volume_mm3 16000000000, voids 0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 80000000.0 | 0.08 |
| `volume_mm3` | 16000000000.0 | 16.0 |

## Verification

- [`tests/ops/arch/test_building.py::test_slab`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/arch/test_building.py)
- [`tests/ops/arch/test_building.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/arch/test_building.py)

[Related operations](../capabilities.md#arch) · [Agent guide](../agent-guide.md) · `cadforai describe arch.slab --format json`
