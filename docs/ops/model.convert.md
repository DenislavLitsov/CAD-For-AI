# model.convert

Tessellate a B-rep into a labelled mesh or rebuild a mesh as a B-rep, measuring the loss.

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh, surface.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | a brep, mesh or closed surface. |
| `to` | `mesh\|brep` | required | mesh or brep. |
| `tol_mm` | `float mm >0 \| None` | `null` | chord tolerance; default settings.tess_tol_mm. |
| `angle_deg` | `float deg \| None` | `null` | angular deflection; default settings.tess_angle_deg. |
| `method` | `faceted\|primitives` | `"faceted"` | mesh -> brep: faceted (exact to the mesh) or primitives (planes only so far: curved regions are E_NOT_IMPLEMENTED). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `chord_tol_mm` | mm | scalar | chord tolerance used (scaled per 2.4; coarsened under max_tris) |
| `volume_delta_pct` | pct | scalar | (converted - source volume) / source volume |
| `max_dev_mm` | mm | scalar | largest sampled distance between source and converted surface |
| `tris` | count | scalar | triangles of the mesh side |
| `faces` | count | scalar | faces of the result (B-rep faces, or named mesh faces) |

## Interpretation

brep -> mesh names every triangle after its B-rep face.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_TOO_LARGE`, `E_NOT_IMPLEMENTED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai model.convert --json -` send just `params` on stdin.

```json
{
  "op": "model.convert",
  "params": {
    "model": "fixture:cube",
    "to": "mesh"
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
    "faces": 6,
    "max_dev_mm": 0,
    "tris": 12,
    "volume_delta_pct": 0
  },
  "method": "exact_mesh",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "model.convert@1.0.0",
  "summary": "volume_delta_pct 0, max_dev_mm 0, tris 12"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_delta_pct` | 0.0 | 1e-09 |
| `faces` | 6 | 0 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai model.convert --json -` send just `params` on stdin.

```json
{
  "op": "model.convert",
  "params": {
    "model": "fixture:sphere:kernel=brep",
    "to": "mesh",
    "tol_mm": 0.05
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `faces` | 1 | 0 |

## Verification

- [`tests/ops/model/test_convert.py::test_brep_sphere_to_mesh_keeps_volume_and_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_convert.py)
- [`tests/ops/model/test_convert.py::test_mesh_to_faceted_brep_and_back`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_convert.py)
- [`tests/ops/model/test_convert.py::test_noop_and_mismatch`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_convert.py)
- [`tests/ops/model/test_convert.py::test_primitives_on_curved_regions_is_not_implemented`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_convert.py)

[Related operations](../capabilities.md#model) · [Agent guide](../agent-guide.md) · `cadforai describe model.convert --format json`
