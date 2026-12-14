# measure.volume

Enclosed volume of a solid and of each body (exact on B-reps, polygon-exact on meshes).

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | a B-rep (sheet parts: their metal) or a mesh. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | enclosed volume of all bodies (voids subtracted) |
| `bodies` | table | table | per body: id (body index in kernel order) and volume_mm3 |

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai measure.volume --json -` send just `params` on stdin.

```json
{
  "op": "measure.volume",
  "params": {
    "model": "fixture:cube"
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
    "bodies": {
      "cols": [
        "id",
        "volume_mm3"
      ],
      "rows": [
        [
          0,
          1000
        ]
      ]
    },
    "volume_mm3": 1000
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.volume@1.0.0",
  "summary": "volume 1000 mm3"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 1000.0 | 1e-06 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai measure.volume --json -` send just `params` on stdin.

```json
{
  "op": "measure.volume",
  "params": {
    "model": "fixture:two_boxes"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 2000.0 | 1e-06 |

## Verification

- [`tests/ops/measure/test_volume.py::test_cube_and_prism_polygon_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_volume.py)
- [`tests/ops/measure/test_volume.py::test_brep_exact_and_bodies`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_volume.py)
- [`tests/ops/measure/test_volume.py::test_hollow_sphere_void`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_volume.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.volume --format json`
