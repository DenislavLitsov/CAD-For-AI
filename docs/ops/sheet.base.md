# sheet.base

A flat sheet-metal part: the sketch's closed profiles as the reference face of a sheet.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `profile` | `SketchIn` | required | sketch (or flat); its loops are the blank. |
| `thickness_mm` | `float mm >0 \| None` | `null` | default: from sheet. |
| `sheet` | `ProfileRef \| None` | `null` | sheet profile: thickness, bend radius, K. |
| `bend_radius_mm` | `float mm >0 \| None` | `null` | inside radius of later bends (default: sheet's, else t). |
| `k_factor` | `float >=0 <=1 \| None` | `null` | neutral fibre from the inside (default: sheet's, else 0.5). |
| `surface` | `inside\|outside\|mid` | `"inside"` | the metal surface the sketch is. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | area of the reference face |
| `volume_mm3` | mm3 | scalar | metal volume (area x thickness) |
| `thickness_mm` | mm | scalar | sheet thickness |

## Interpretation

Explicit values override the profile; a defaulted K or radius warns W_ESTIMATE. Roles face; free edges
<feature>.edge[<sketch edge key>] (sketch.rect: base.edge[e]).

[Diagnostics](../errors.md) include `E_PARAM_MISSING`, `E_PARAM_RANGE`, `E_GEOM_EMPTY`, `E_PROFILE_NOT_FOUND`, `W_ESTIMATE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai sheet.base --json -` send just `params` on stdin.

```json
{
  "op": "sheet.base",
  "params": {
    "profile": "fixture:part_rect:w_mm=40,h_mm=20",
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
    "area_mm2": 800,
    "thickness_mm": 2,
    "volume_mm3": 1600
  },
  "method": "exact_brep",
  "models": {
    "out": "base1@v1"
  },
  "ok": true,
  "op": "sheet.base@1.0.0",
  "summary": "area_mm2 800, volume_mm3 1600, thickness_mm 2 (estimate)",
  "warn": [
    {
      "code": "W_ESTIMATE",
      "msg": "bend radius 2 mm and k_factor 0.5 assumed (no value or sheet profile): flat lengths depend on it; pass k_factor / bend_radius_mm or sheet=sheet:<id>"
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 800.0 | 0.0001 |
| `volume_mm3` | 1600.0 | 0.001 |

## Verification

- [`tests/ops/sheet/test_base.py::test_t2_on_a_40_by_20_face`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_base.py)
- [`tests/ops/sheet/test_base.py::test_holes_stay_holes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_base.py)
- [`tests/ops/sheet/test_base.py::test_profile_defaults_and_explicit_overrides`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_base.py)
- [`tests/ops/sheet/test_base.py::test_no_thickness_is_a_missing_param`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_base.py)

[Related operations](../capabilities.md#sheet) · [Agent guide](../agent-guide.md) · `cadforai describe sheet.base --format json`
