# part.move_face

Move a planar face along its normal and let the neighbours follow.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `face` | `OneFace` | required | one planar face. |
| `distance_mm` | `float mm` | required | distance along the outward normal (negative: into the material). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the result |

## Interpretation

The selected plane moves along its outward normal. Neighbours are trimmed or extended.
An offset that loses the selected plane or a solid fails. Zero keeps the shape.

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_GEOM_EMPTY`, `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_REF_NOT_FOUND`, `E_KERNEL_MISMATCH`.

## Example 1

plate.end of the 60 x 40 x 8 plate moved by +2 along its normal: 60 x 40 x 10 = 24000

Pass this object to the MCP tool `cad_call`. For `cadforai part.move_face --json -` send just `params` on stdin.

```json
{
  "op": "part.move_face",
  "params": {
    "distance_mm": 2,
    "face": "plate.end",
    "model": "fixture:part_plate"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-06
  },
  "data": {
    "volume_mm3": 24000
  },
  "method": "exact_brep",
  "models": {
    "out": "part_plate@v1"
  },
  "ok": true,
  "op": "part.move_face@1.0.0",
  "summary": "volume_mm3 24000"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 24000.0 | 0.024 |

## Verification

- [`tests/ops/part/test_direct.py::test_move_face`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_direct.py)
- [`tests/ops/part/test_direct.py::test_move_face_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_direct.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.move_face --format json`
