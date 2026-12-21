# std.extrusion

Extrude a standard profile and report section properties.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `profile` | `str` | `"square20"` | section designation, with square20 denoting a solid 20 mm square. |
| `length_mm` | `float mm >0` | `100` | extrusion length. |
| `material` | `ProfileRef \| None` | `null` | material profile for calculating mass. Defaults to the project material. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `iyy_mm4` | mm4 | scalar | centroidal second moment about Y |
| `volume_mm3` | mm3 | scalar | ideal area times length |
| `centroid_mm` | mm | vec2 | centroid from lower left corner |
| `density_g_cm3` | g_cm3 | scalar | density from material or null |
| `area_mm2` | mm2 | scalar | profile cross-sectional area |
| `ixx_mm4` | mm4 | scalar | second moment of area about the centroidal x axis |
| `mass_g` | g | scalar | mass for the selected material |
| `material_profile` | ref | scalar | effective material profile used to compute mass |

## Interpretation

Examples include square20, round16, rect40x20, tube20x2, box30x20x2, angle30x20x2 and i30x60x3x4.
Centroid is from the lower left. The mesh is centred on it. Mass needs a material profile.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PROFILE_INVALID`, `E_PROFILE_NOT_FOUND`, `E_GEOM_OP_FAILED`.

## Example 1

solid square of side 20 mm, A = 20^2 and Ixx = 20^4 / 12

Pass this object to the MCP tool `cad_call`. For `cadforai std.extrusion --json -` send just `params` on stdin.

```json
{
  "op": "std.extrusion",
  "params": {
    "length_mm": 100,
    "profile": "square20"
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
    "area_mm2": 400,
    "centroid_mm": [
      10,
      10
    ],
    "density_g_cm3": 1.24,
    "ixx_mm4": 13333.33,
    "iyy_mm4": 13333.33,
    "mass_g": 49.6,
    "material_profile": "material:pla",
    "volume_mm3": 40000
  },
  "method": "tess",
  "models": {
    "out": "extrusion1@v1"
  },
  "ok": true,
  "op": "std.extrusion@1.0.0",
  "summary": "area_mm2 400, ixx_mm4 13333.33, iyy_mm4 13333.33"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 400 | 0.00039999999999999996 |
| `ixx_mm4` | 13333.333333333 | 0.013333333333333 |

## Verification

- [`tests/ops/std/test_stock.py::test_stock`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_stock.py)
- [`tests/ops/std/test_stock.py::test_bad_input`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_stock.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.extrusion --format json`
