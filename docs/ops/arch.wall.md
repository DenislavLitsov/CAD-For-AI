# arch.wall

A wall along a centre-line polyline, mitred at the corners.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path_mm` | `list[tuple[float, float]]` | required | centre line of the wall in plan (x, y). |
| `height_mm` | `float mm >0` | required | wall height above its base. |
| `thickness_mm` | `float mm >0` | required | wall thickness, centred on the path. |
| `base_z_mm` | `float mm` | `0.0` | elevation of the wall base. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `segments` | count | scalar | number of straight segments |
| `volume_mm3` | mm3 | scalar | wall volume |
| `length_mm` | mm | scalar | length of the wall's centre line |

## Interpretation

Straight and turning paths are centered on the given plan. Repeat the first point to close a perimeter.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_KERNEL_MISMATCH`, `E_MODEL_INVALID`, `E_GEOM_OP_FAILED`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `W_ESTIMATE`, `W_NAMES_RESET`.

## Example 1

a straight wall: 1000 x 200 x 2500 = 5.0e8 mm3

Pass this object to the MCP tool `cad_call`. For `cadforai arch.wall --json -` send just `params` on stdin.

```json
{
  "op": "arch.wall",
  "params": {
    "height_mm": 2500,
    "path_mm": [
      [
        0,
        0
      ],
      [
        1000,
        0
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
    "length_mm": 1000,
    "segments": 1,
    "volume_mm3": 500000000
  },
  "method": "exact_brep",
  "models": {
    "out": "wall1@v1"
  },
  "ok": true,
  "op": "arch.wall@1.0.0",
  "summary": "volume_mm3 500000000, length_mm 1000, segments 1"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 500000000.0 | 0.5 |
| `length_mm` | 1000.0 | 1.0000000000000002e-06 |

## Verification

- [`tests/ops/arch/test_building.py::test_wall`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/arch/test_building.py)
- [`tests/ops/arch/test_building.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/arch/test_building.py)

[Related operations](../capabilities.md#arch) · [Agent guide](../agent-guide.md) · `cadforai describe arch.wall --format json`
