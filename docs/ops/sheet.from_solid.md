# sheet.from_solid

Recognise a constant-thickness solid as a sheet-metal part (reference shell + thickness).

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | a constant-thickness solid: planar walls, concentric bends. |
| `surface` | `inside\|outside` | `"inside"` | reference surface: inside (smaller bend radii) or outside. |
| `k_factor` | `float >=0 <=1 \| None` | `null` | neutral fibre for unfolding (default: sheet's, else 0.5 with W_ESTIMATE). |
| `sheet` | `ProfileRef \| None` | `null` | a sheet profile giving the K-factor. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `thickness_mm` | mm | scalar | sheet thickness |
| `bends` | count | scalar | bends (cylindrical faces of the reference surface) |
| `area_mm2` | mm2 | scalar | area of the reference surface |

## Interpretation

sheet_shells finds the surfaces and thickness; the chosen one must thicken back into the solid, else
E_GEOM_OP_FAILED (varying thickness). Faces keep their names; the bend radius is the inside one.

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_KERNEL_MISMATCH`, `W_ESTIMATE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai sheet.from_solid --json -` send just `params` on stdin.

```json
{
  "op": "sheet.from_solid",
  "params": {
    "model": "fixture:part_solid_l"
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
    "area_mm2": 451.416,
    "bends": 1,
    "thickness_mm": 2
  },
  "method": "exact_brep",
  "models": {
    "out": "part_solid_l@v1"
  },
  "ok": true,
  "op": "sheet.from_solid@1.0.0",
  "summary": "thickness_mm 2, bends 1, area_mm2 451.416 (estimate)",
  "warn": [
    {
      "code": "W_ESTIMATE",
      "msg": "k_factor 0.5 assumed (no value or sheet profile): flat lengths depend on it; pass k_factor / bend_radius_mm or sheet=sheet:<id>"
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `thickness_mm` | 2.0 | 1e-06 |
| `bends` | 1.0 | 0.0 |

## Verification

- [`tests/ops/sheet/test_from_solid.py::test_2mm_l_profile_gives_thickness_and_one_bend`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_from_solid.py)
- [`tests/ops/sheet/test_from_solid.py::test_varying_thickness_fails`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_from_solid.py)
- [`tests/ops/sheet/test_from_solid.py::test_round_trip_unfolds_like_the_sheet`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_from_solid.py)
- [`tests/ops/sheet/test_from_solid.py::test_outside_surface_unfolds_like_the_inside`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_from_solid.py)

[Related operations](../capabilities.md#sheet) · [Agent guide](../agent-guide.md) · `cadforai describe sheet.from_solid --format json`
