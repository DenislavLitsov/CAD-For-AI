# std.gear_helical

Make a helical gear from its normal module and helix angle.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `any`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `module_mm` | `float mm >0` | required | normal module. |
| `teeth` | `int` | required | tooth count. |
| `helix_deg` | `float deg` | required | signed helix angle at the pitch cylinder. |
| `width_mm` | `float mm >0` | required | axial face width. |
| `pressure_deg` | `float deg` | `20` | normal pressure angle. |
| `kernel` | `mesh\|brep` | `"mesh"` | mesh or B-rep output. |
| `bore_mm` | `float mm >=0` | `0` | optional cylindrical through bore. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `pitch_d_mm` | mm | scalar | transverse pitch diameter |
| `lead_mm` | mm | scalar | axial advance for one turn of a tooth |
| `transverse_module_mm` | mm | scalar | module in the radial section |
| `transverse_pressure_deg` | deg | scalar | pressure angle in the radial section |
| `root_d_mm` | mm | scalar | root diameter |
| `tip_d_mm` | mm | scalar | tip diameter |
| `twist_deg` | deg | scalar | signed rotation between end faces |
| `volume_mm3` | mm3 | scalar | volume of the finished gear |

## Interpretation

Positive helix turns counterclockwise as Z rises. Lead is signed, null for a straight tooth.
Uses transverse involutes with normal-system tooth heights and sharp root extensions.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_TOO_LARGE`, `E_DEP_MISSING`, `E_GEOM_OP_FAILED`.

## Example 1

normal module times tooth count divided by cos(beta) = 40 / cos(20 deg) mm

Pass this object to the MCP tool `cad_call`. For `cadforai std.gear_helical --json -` send just `params` on stdin.

```json
{
  "op": "std.gear_helical",
  "params": {
    "helix_deg": 20,
    "module_mm": 2,
    "teeth": 20,
    "width_mm": 10
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.01
  },
  "data": {
    "lead_mm": 367.416,
    "pitch_d_mm": 42.567,
    "root_d_mm": 37.567,
    "tip_d_mm": 46.567,
    "transverse_module_mm": 2.128,
    "transverse_pressure_deg": 21.17,
    "twist_deg": 9.798,
    "volume_mm3": 13934.73
  },
  "method": "tess",
  "models": {
    "out": "gear_helical1@v1"
  },
  "ok": true,
  "op": "std.gear_helical@1.0.0",
  "summary": "pitch_d_mm 42.567, lead_mm 367.416, transverse_module_mm 2.128"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `pitch_d_mm` | 42.567110899 | 4.2567110899e-05 |

## Verification

- [`tests/ops/std/test_transmission.py::test_helical`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_transmission.py)
- [`tests/ops/std/test_transmission.py::test_helical_brep`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_transmission.py)
- [`tests/ops/std/test_transmission.py::test_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_transmission.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.gear_helical --format json`
