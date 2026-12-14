# part.primitive

An exact box, cylinder, sphere, cone or torus with named faces.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `shape` | `box\|cylinder\|sphere\|cone\|torus` | required | picks the size parameters below. |
| `size_mm` | `tuple[float, float, float] mm \| None` | `null` | box [x, y, z]. |
| `r_mm` | `float mm >0 \| None` | `null` | radius (cone: bottom; torus: major). |
| `h_mm` | `float mm >0 \| None` | `null` | height along z. |
| `r2_mm` | `float mm >=0 \| None` | `null` | cone top radius (0: pointed). |
| `minor_r_mm` | `float mm >0 \| None` | `null` | torus tube radius. |
| `align` | `center\|min` | `"center"` | center, or min (bounding-box corner at the origin). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | solid volume |
| `area_mm2` | mm2 | scalar | surface area |
| `faces` | count | scalar | B-rep faces |

## Interpretation

Roles: box top bottom side[+x|-x|+y|-y]; cylinder, cone top bottom wall; sphere, torus surface. Sizes the
shape does not use: E_PARAM_CONFLICT.

[Diagnostics](../errors.md) include `E_PARAM_MISSING`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.primitive --json -` send just `params` on stdin.

```json
{
  "op": "part.primitive",
  "params": {
    "shape": "box",
    "size_mm": [
      10,
      20,
      30
    ]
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
    "area_mm2": 2200,
    "faces": 6,
    "volume_mm3": 6000
  },
  "method": "exact_brep",
  "models": {
    "out": "primitive1@v1"
  },
  "ok": true,
  "op": "part.primitive@1.0.0",
  "summary": "volume_mm3 6000, area_mm2 2200, faces 6"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 6000.0 | 1e-06 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai part.primitive --json -` send just `params` on stdin.

```json
{
  "op": "part.primitive",
  "params": {
    "h_mm": 20,
    "r_mm": 5,
    "shape": "cylinder"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 1570.796327 | 1e-05 |

## Verification

- [`tests/ops/part/test_primitive.py::test_box_volume_area_and_roles`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_primitive.py)
- [`tests/ops/part/test_primitive.py::test_round_primitives_match_closed_forms`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_primitive.py)
- [`tests/ops/part/test_primitive.py::test_align_min_puts_the_box_corner_at_the_origin`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_primitive.py)
- [`tests/ops/part/test_primitive.py::test_sizes_the_shape_does_not_use_conflict`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_primitive.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.primitive --format json`
