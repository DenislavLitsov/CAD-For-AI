# measure.gdt

Measure flatness, parallelism or cylindrical position against a tolerance frame.

**Stable** · version 0.1.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid whose faces the frame controls. |
| `frame` | `dict` | required | {"type": "flatness" \| "parallelism" \| "position" \| ..., "target": selector, "tol_mm": ..., "datums"}. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `tol_mm` | mm | scalar | specified tolerance |
| `margin_mm` | mm | scalar | signed tolerance remaining |
| `direction` | factor | vec3 | band normal or nominal axis |
| `point_a_mm` | mm | vec3 | high point or extreme measured axis endpoint |
| `point_b_mm` | mm | vec3 | low point or corresponding nominal point |
| `samples` | count | scalar | vertices in the region |
| `basis` | str | scalar | method used for the region |
| `value_mm` | mm | scalar | the measured tolerance zone: e.g. flatness = max - min distance to the best plane |
| `ok` | bool | scalar | value_mm within the frame's tolerance (tol_mm) |

## Interpretation

Flatness uses a least-squares plane. Parallelism takes one planar datum face.
Position uses twice the largest axis offset at either end relative to nominal_mm [x,y,z].
Use an axis vector, a planar datum normal, or the default +Z. All coordinates are in the model frame.

[Diagnostics](../errors.md) include `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`, `E_GEOM_EMPTY`, `E_TOO_LARGE`.

## Example 1

the top face of the 10 x 20 x 30 box is planar: every point lies on its best plane, so max minus min distance to the best plane is 0.000 (within tol_mm 0.01: ok)

Pass this object to the MCP tool `cad_call`. For `cadforai measure.gdt --json -` send just `params` on stdin.

```json
{
  "op": "measure.gdt",
  "params": {
    "frame": {
      "target": "box.top",
      "tol_mm": 0.01,
      "type": "flatness"
    },
    "model": "fixture:box"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-09
  },
  "checks": {
    "cols": [
      "id",
      "status",
      "value",
      "limit",
      "margin"
    ],
    "rows": [
      [
        "gdt.value_mm",
        "pass",
        0,
        0.01,
        0.01
      ]
    ]
  },
  "data": {
    "basis": "least_squares_plane",
    "direction": [
      0,
      0,
      1
    ],
    "margin_mm": 0.01,
    "ok": true,
    "point_a_mm": [
      -5,
      -10,
      30
    ],
    "point_b_mm": [
      -5,
      -10,
      30
    ],
    "samples": 4,
    "tol_mm": 0.01,
    "value_mm": 0
  },
  "method": "sampled",
  "ok": true,
  "op": "measure.gdt@0.1.0",
  "summary": "flatness 0 mm, limit 0.01 mm, margin 0.01 mm",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `value_mm` | 0.0 | 1e-09 |
| `ok` | True | 0 |

## Example 2

a nominally flat ring with a 0.05 mm rise: the torus R 20, r 0.025 resting on z = 0 fills 0 <= z <= 2 r = 0.05; the best plane is z = 0.025 and the points lie -0.025 .. +0.025 from it, so max minus min distance = 0.050 (> tol_mm 0.01: not ok); relative tolerance 1e-3 for the polygonal tube

Pass this object to the MCP tool `cad_call`. For `cadforai measure.gdt --json -` send just `params` on stdin.

```json
{
  "op": "measure.gdt",
  "params": {
    "frame": {
      "target": "all",
      "tol_mm": 0.01,
      "type": "flatness"
    },
    "model": "fixture:torus:major_mm=20,minor_mm=0.025"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `value_mm` | 0.05 | 5e-05 |
| `ok` | False | 0 |

## Verification

- [`tests/ops/measure/test_gdt.py::test_flatness`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_gdt.py)
- [`tests/ops/measure/test_gdt.py::test_cylinder_position`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_gdt.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.gdt --format json`
