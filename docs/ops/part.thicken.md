# part.thicken

Thicken a face or open shell into a solid of constant thickness.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | faces or an open shell. |
| `thickness_mm` | `float mm >0` | required | thickness along the face normals. |
| `both` | `bool` | `false` | thicken thickness_mm / 2 to each side. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the result |

## Interpretation

Use a single face or connected open shell. The total thickness stays the same with both=true.
Inspect tight corners and curved regions for offset conflicts.

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_GEOM_EMPTY`, `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_REF_NOT_FOUND`, `E_KERNEL_MISMATCH`.

## Example 1

a 20 x 30 planar face thickened by 2: 20 x 30 x 2 = 1200

Pass this object to the MCP tool `cad_call`. For `cadforai part.thicken --json -` send just `params` on stdin.

```json
{
  "op": "part.thicken",
  "params": {
    "model": "fixture:part_face:w_mm=20,h_mm=30",
    "thickness_mm": 2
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
    "volume_mm3": 1200
  },
  "method": "exact_brep",
  "models": {
    "out": "part_face@v1"
  },
  "ok": true,
  "op": "part.thicken@1.0.0",
  "summary": "volume_mm3 1200"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 1200.0 | 0.0012 |

## Verification

- [`tests/ops/part/test_direct.py::test_thicken`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_direct.py)
- [`tests/ops/part/test_direct.py::test_thicken_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_direct.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.thicken --format json`
