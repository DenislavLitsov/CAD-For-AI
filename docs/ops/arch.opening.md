# arch.opening

Cut a door or window opening through a wall.

**Stable** · version 1.0.0

Requires `brep`.

Accepted model kinds include brep.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `wall` | `BrepIn` | required | the wall solid. |
| `at_mm` | `tuple[float, float] mm` | required | centre of the opening along the wall (from the wall's middle) and its sill height. |
| `width_mm` | `float mm >0` | required | opening width. |
| `height_mm` | `float mm >0` | required | opening height above the sill. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the next version of wall) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume remaining in the wall |
| `center_mm` | mm | vec3 | position of the centre of the cut |
| `segment` | count | scalar | zero-based wall segment |
| `removed_mm3` | mm3 | scalar | volume cut out of the wall |

## Interpretation

The first coordinate is the signed distance from the middle of the entire path. The second is the sill above the wall base.
The opening must fit on one clear straight segment. Plain rectangular solids use their longer horizontal axis.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_KERNEL_MISMATCH`, `E_MODEL_INVALID`, `E_GEOM_OP_FAILED`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `W_ESTIMATE`, `W_NAMES_RESET`.

## Example 1

a 900 x 2100 door through a 200 thick wall: 900 x 2100 x 200 = 3.78e8 mm3

Pass this object to the MCP tool `cad_call`. For `cadforai arch.opening --json -` send just `params` on stdin.

```json
{
  "op": "arch.opening",
  "params": {
    "at_mm": [
      0,
      0
    ],
    "height_mm": 2100,
    "wall": "fixture:box:x_mm=3000,y_mm=200,z_mm=2500,kernel=brep",
    "width_mm": 900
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
    "center_mm": [
      0,
      0,
      1050
    ],
    "removed_mm3": 378000000,
    "segment": 0,
    "volume_mm3": 1122000000
  },
  "method": "exact_brep",
  "models": {
    "out": "box@v1"
  },
  "ok": true,
  "op": "arch.opening@1.0.0",
  "summary": "removed_mm3 378000000, volume_mm3 1122000000, segment 0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `removed_mm3` | 378000000.0 | 0.378 |

## Verification

- [`tests/ops/arch/test_building.py::test_opening`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/arch/test_building.py)
- [`tests/ops/arch/test_building.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/arch/test_building.py)

[Related operations](../capabilities.md#arch) · [Agent guide](../agent-guide.md) · `cadforai describe arch.opening --format json`
