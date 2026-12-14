# mesh.primitive

A labelled mesh box, cylinder, sphere, cone, torus or capsule.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `shape` | `box\|cylinder\|sphere\|cone\|torus\|capsule` | required | the solid (sizes below). |
| `size_mm` | `tuple[float, float, float] mm \| None` | `null` | box edges. |
| `r_mm` | `float mm >0 \| None` | `null` | radius (cone: bottom; torus: major). |
| `h_mm` | `float mm >0 \| None` | `null` | height (capsule: overall, >= 2 r_mm). |
| `r2_mm` | `float mm >=0 \| None` | `null` | cone top radius (0 = pointed). |
| `minor_r_mm` | `float mm >0 \| None` | `null` | torus tube radius. |
| `segments` | `int \| None` | `null` | per circle (default from tess_tol_mm). |
| `center` | `bool` | `true` | centred on 0; false: on z = 0. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the tessellated solid |
| `area_mm2` | mm2 | scalar | surface area of the tessellated solid |
| `tris` | count | scalar | triangles |

## Interpretation

Roles as part.primitive; polygon-exact volumes.

[Diagnostics](../errors.md) include `E_TOO_LARGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.primitive --json -` send just `params` on stdin.

```json
{
  "op": "mesh.primitive",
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
    "rel": 1e-09
  },
  "data": {
    "area_mm2": 2200,
    "tris": 12,
    "volume_mm3": 6000
  },
  "method": "exact_mesh",
  "models": {
    "out": "primitive1@v1"
  },
  "ok": true,
  "op": "mesh.primitive@1.0.0",
  "summary": "volume_mm3 6000, area_mm2 2200, tris 12"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 6000.0 | 1e-06 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.primitive --json -` send just `params` on stdin.

```json
{
  "op": "mesh.primitive",
  "params": {
    "h_mm": 20,
    "r_mm": 5,
    "segments": 64,
    "shape": "cylinder"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 1568.2742452729694 | 1e-06 |

## Verification

- [`tests/ops/mesh/test_primitive.py::test_box`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_primitive.py)
- [`tests/ops/mesh/test_primitive.py::test_cylinder`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_primitive.py)
- [`tests/ops/mesh/test_primitive.py::test_cone_torus_capsule`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_primitive.py)
- [`tests/ops/mesh/test_primitive.py::test_sphere`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_primitive.py)
- [`tests/ops/mesh/test_primitive.py::test_cone_wider_at_the_top_and_declared_accuracy`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_primitive.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.primitive --format json`
