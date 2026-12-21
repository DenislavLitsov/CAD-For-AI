# gen.grid_bin

A storage bin sized in grid units for a modular base plate.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `units_x` | `int` | required | grid units along x. |
| `units_y` | `int` | required | grid units along y. |
| `units_z` | `int` | required | height units. |
| `grid_mm` | `float mm >0` | `42` | grid pitch. |
| `height_unit_mm` | `float mm >0` | `7` | height of one unit. |
| `clearance_mm` | `float mm >=0` | `0.5` | total play per side pair (the footprint is n x grid - clearance). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `outer_mm` | mm | vec3 | outer size x, y, z |
| `volume_mm3` | mm3 | scalar | volume of the bin |
| `inner_mm` | mm | vec3 | clear cavity extents above the floor |
| `feet` | count | scalar | number of locating feet |
| `wall_mm` | mm | scalar | side wall thickness |

## Interpretation

Generic grid, with a locating foot per cell, rounded walls and an open top.
Footprint is pitch times count minus total clearance. Check your base plate before printing.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_GEOM_OP_FAILED`, `E_TOO_LARGE`.

## Example 1

footprint = n x grid - clearance: 2 x 42 - 0.5 = 83.5 and 1 x 42 - 0.5 = 41.5

Pass this object to the MCP tool `cad_call`. For `cadforai gen.grid_bin --json -` send just `params` on stdin.

```json
{
  "op": "gen.grid_bin",
  "params": {
    "units_x": 2,
    "units_y": 1,
    "units_z": 3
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
    "feet": 2,
    "inner_mm": [
      80.3,
      38.3,
      17.16
    ],
    "outer_mm": [
      83.5,
      41.5,
      21
    ],
    "volume_mm3": 18384.97,
    "wall_mm": 1.6
  },
  "method": "exact_mesh",
  "models": {
    "out": "grid_bin1@v1"
  },
  "ok": true,
  "op": "gen.grid_bin@1.0.0",
  "summary": "outer_mm (83.5, 41.5, 21), volume_mm3 18384.97, inner_mm (80.3, 38.3, 17.16)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `outer_mm[0]` | 83.5 | 8.35e-08 |
| `outer_mm[1]` | 41.5 | 4.15e-08 |

## Verification

- [`tests/ops/gen/test_accessories.py::test_bin`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_accessories.py)
- [`tests/ops/gen/test_accessories.py::test_invalid_sizes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_accessories.py)

[Related operations](../capabilities.md#gen) · [Agent guide](../agent-guide.md) · `cadforai describe gen.grid_bin --format json`
