# calc.section

Get centroid, area and bending properties of a sharp-cornered section.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `shape` | `rect\|circle\|tube\|rect_tube\|i\|channel\|angle` | required | channel opens right, angle legs extend right and up. |
| `dims` | `dict` | required | b_mm,h_mm or d_mm. Tube od_mm,id_mm. Walls t_mm or web/flange tw_mm,tf_mm. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | cross-sectional area |
| `ixx_mm4` | mm4 | scalar | centroidal second moment about x |
| `iyy_mm4` | mm4 | scalar | centroidal second moment about y |
| `j_mm4` | mm4 | scalar | polar area moment, Ixx + Iyy |
| `zx_mm3` | mm3 | scalar | elastic modulus about x, farthest fiber |
| `zy_mm3` | mm3 | scalar | elastic modulus about y, farthest fiber |
| `centroid_mm` | mm | vec2 | x,y from lower left of bounding box |

## Interpretation

Axes pass through the centroid. x is horizontal. For torsion use calc.torsion.

[Diagnostics](../errors.md) include `E_PARAM_MISSING`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_PARAM_UNKNOWN`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai calc.section --json -` send just `params` on stdin.

```json
{
  "op": "calc.section",
  "params": {
    "dims": {
      "b_mm": 20,
      "h_mm": 10
    },
    "shape": "rect"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-10
  },
  "data": {
    "area_mm2": 200,
    "centroid_mm": [
      10,
      5
    ],
    "ixx_mm4": 1666.67,
    "iyy_mm4": 6666.67,
    "j_mm4": 8333.33,
    "zx_mm3": 333.33,
    "zy_mm3": 666.67
  },
  "method": "analytic",
  "ok": true,
  "op": "calc.section@1.0.0",
  "summary": "area_mm2 200, ixx_mm4 1666.67, iyy_mm4 6666.67"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 200 | 1e-08 |
| `ixx_mm4` | 1666.666667 | 1e-05 |

## Verification

- [`tests/ops/calc/test_sections.py::test_rectangle`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_sections.py)
- [`tests/ops/calc/test_sections.py::test_profiles`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/calc/test_sections.py)

[Related operations](../capabilities.md#calc) · [Agent guide](../agent-guide.md) · `cadforai describe calc.section --format json`
