# measure.capacity

Liquid an open container holds when filled from above until it spills.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the container (sealed voids inside it hold nothing). |
| `up` | `Dir3` | `"+z"` | the direction the liquid surface faces (+z: filled from above). |
| `voxel_mm` | `float mm >0 \| None` | `null` | resolution of the scan that finds basins; default the thinnest wall / 4. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `capacity_ml` | ml | scalar | liquid held when filled until it spills |
| `cavity_mm3` | mm3 | scalar | the same liquid volume in mm3 |
| `fill_height_mm` | mm | scalar | liquid depth: spill level minus the lowest wetted point |
| `spill_at_mm` | mm | vec3 | where the liquid first escapes (a point on the lowest rim) |

## Interpretation

A conservative voxel scan (thin walls hold) finds the basins; each spill height is bisected on the exact
solid (leaks narrower than a voxel count), the first wins; the liquid volume is exact (B-reps:
BRepAlgoAPI_Cut). Several basins fill to the first spill level. No basin found: method voxel.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_PARAM_RANGE`, `E_TOO_LARGE`.

## Example 1

a tube is open at both ends: it holds nothing

Pass this object to the MCP tool `cad_call`. For `cadforai measure.capacity --json -` send just `params` on stdin.

```json
{
  "op": "measure.capacity",
  "params": {
    "model": "fixture:tube",
    "up": "+z"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.5
  },
  "data": {
    "capacity_ml": 0,
    "cavity_mm3": 0,
    "fill_height_mm": 0,
    "spill_at_mm": null
  },
  "method": "voxel",
  "ok": true,
  "op": "measure.capacity@1.0.0",
  "summary": "holds no liquid filled along up (no basin wider than about 0.999 mm)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `capacity_ml` | 0.0 | 1e-09 |

## Verification

- [`tests/ops/measure/test_capacity.py::test_cup_holds_133_932_ml`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_capacity.py)
- [`tests/ops/measure/test_capacity.py::test_cup_brep_is_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_capacity.py)
- [`tests/ops/measure/test_capacity.py::test_notch_lowers_the_fill_height`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_capacity.py)
- [`tests/ops/measure/test_capacity.py::test_up_direction`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_capacity.py)
- [`tests/ops/measure/test_capacity.py::test_no_cavity_holds_nothing`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_capacity.py)
- [`tests/ops/measure/test_capacity.py::test_two_basins_fill_to_the_first_spill`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_capacity.py)
- [`tests/ops/measure/test_capacity.py::test_wall_thinner_than_the_voxel_holds`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_capacity.py)
- [`tests/ops/measure/test_capacity.py::test_leak_narrower_than_the_voxel`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_capacity.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.capacity --format json`
