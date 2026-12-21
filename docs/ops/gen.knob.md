# gen.knob

A knob for a round shaft, plain, knurled or fluted.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `d_mm` | `float mm >0` | required | outer diameter. |
| `h_mm` | `float mm >0` | required | height. |
| `shaft_d_mm` | `float mm >0` | required | bore diameter (through). |
| `grip` | `none\|knurl\|flutes` | `"none"` | none, knurl (a diamond pattern) or flutes (axial grooves). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the knob |
| `bore_mm` | mm | scalar | inscribed bore diameter |
| `grip_depth_mm` | mm | scalar | maximum radial grip depth |
| `repeats` | count | scalar | grip repeats around one ring |
| `min_wall_mm` | mm | scalar | lower wall estimate between bore and grip |

## Interpretation

The upper envelope is d_mm. The through bore is vertical. Include the desired diametral fit in shaft_d_mm.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_GEOM_OP_FAILED`, `E_TOO_LARGE`.

## Example 1

a plain d20 h10 cylinder with a d6 bore: pi (10^2 - 3^2) 10 = 2858.849 mm3

Pass this object to the MCP tool `cad_call`. For `cadforai gen.knob --json -` send just `params` on stdin.

```json
{
  "op": "gen.knob",
  "params": {
    "d_mm": 20,
    "h_mm": 10,
    "shaft_d_mm": 6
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
    "bore_mm": 6,
    "grip_depth_mm": 0,
    "min_wall_mm": 6.998,
    "repeats": 0,
    "volume_mm3": 2858.26
  },
  "method": "exact_mesh",
  "models": {
    "out": "knob1@v1"
  },
  "ok": true,
  "op": "gen.knob@1.0.0",
  "summary": "volume_mm3 2858.26, bore_mm 6, repeats 0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 2858.849314766712 | 2.858849314766712 |

## Verification

- [`tests/ops/gen/test_accessories.py::test_knob`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_accessories.py)
- [`tests/ops/gen/test_accessories.py::test_invalid_sizes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_accessories.py)

[Related operations](../capabilities.md#gen) · [Agent guide](../agent-guide.md) · `cadforai describe gen.knob --format json`
