# gen.vessel

Open-top vessel from a wall centre radius r(theta, z); equally wide wall on every layer.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `mid_radius_mm` | `str \| list[list[float]] mm` | required | wall centre: string in z (mm), theta (deg), "30" a cylinder; or [[z_mm, r_mm]]. |
| `height_mm` | `float mm >0` | required | total height (rim top). |
| `wall_mm` | `float mm >0` | required | wall width in the layer plane. |
| `floor_mm` | `float mm >0` | required | floor thickness. |
| `twist_deg` | `float deg` | `0` | pattern turn, bottom to top (spiral ribs). |
| `lip` | `round\|flat` | `"round"` | round or flat. |
| `layer_mm` | `float mm >0` | `0.2` | ring spacing. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `wall_width_min_mm` | mm | scalar | narrowest wall on any layer between floor and lip (exact slices) |
| `wall_width_max_mm` | mm | scalar | widest wall on any layer between floor and lip |
| `capacity_ml` | ml | scalar | inner volume from the floor to the rim |
| `volume_mm3` | mm3 | scalar | material volume |

## Interpretation

e.g. "30 + 2*sin(radians(6*theta))"; rings offset +-wall/2 in their plane, one per layer; widths on exact
slices; chords within 0.002 mm; capacity exact for the mesh.

[Diagnostics](../errors.md) include `E_EXPR_INVALID`, `E_GEOM_OP_FAILED`, `E_PARAM_RANGE`.

## Example 1

a cylinder r 30 (wall centre), wall 1.6: capacity pi 29.2^2 (20 - 1.6) / 1000 = 49.29 ml (288 columns)

Pass this object to the MCP tool `cad_call`. For `cadforai gen.vessel --json -` send just `params` on stdin.

```json
{
  "op": "gen.vessel",
  "params": {
    "floor_mm": 1.6,
    "height_mm": 20,
    "mid_radius_mm": "30",
    "wall_mm": 1.6
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.0019,
    "rel": 1e-09
  },
  "data": {
    "capacity_ml": 49.28,
    "volume_mm3": 10264.51,
    "wall_width_max_mm": 1.6,
    "wall_width_min_mm": 1.6
  },
  "method": "exact_mesh",
  "models": {
    "out": "vessel1@v1"
  },
  "ok": true,
  "op": "gen.vessel@1.0.0",
  "summary": "vessel 20 mm, wall 1.600..1.600 mm on 88 layers, capacity 49.28 ml, 10.26 cm3"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `wall_width_min_mm` | 1.6 | 0.005 |
| `wall_width_max_mm` | 1.6 | 0.005 |
| `capacity_ml` | 49.286 | 0.01 |

## Verification

- [`tests/ops/gen/test_vessel.py::test_cylinder_wall_and_capacity`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_vessel.py)
- [`tests/ops/gen/test_vessel.py::test_ribbed_twisted_wall_stays_constant`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_vessel.py)
- [`tests/ops/gen/test_vessel.py::test_table_radius_and_flat_lip`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_vessel.py)
- [`tests/ops/gen/test_vessel.py::test_bad_radius`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_vessel.py)
- [`tests/ops/gen/test_vessel.py::test_twisted_capacity_is_the_meshs_cavity`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_vessel.py)
- [`tests/ops/gen/test_vessel.py::test_quantity_radius`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_vessel.py)

[Related operations](../capabilities.md#gen) · [Agent guide](../agent-guide.md) · `cadforai describe gen.vessel --format json`
