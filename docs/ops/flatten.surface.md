# flatten.surface

Flatten faces into a 2D pattern with the strain it needs.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part. |
| `faces` | `FaceSel` | required | the faces to flatten (developable faces flatten without strain). |
| `tol_mm` | `float mm >0` | `0.01` | tessellation tolerance for other B-rep patches. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `mapping` | str | scalar | development type |
| `source_area_mm2` | mm2 | scalar | area before unwrapping |
| `area_mm2` | mm2 | scalar | area of the flat pattern |
| `max_strain_pct` | pct | scalar | largest length change of the flattening |

## Interpretation

OUTLINE contains the boundary. Simple planes, cylinders and cones use exact developments.
Other connected open patches use a least-squares conformal map. Check max_strain_pct on triangle edges.
An inverted or overlapping pattern fails. Use sheet.unfold for a sheet neutral fibre.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_GEOM_EMPTY`, `E_TOO_LARGE`, `W_ESTIMATE`.

## Example 1

a cylinder wall r10 h20 is developable: a 2 pi 10 x 20 rectangle, strain 0

Pass this object to the MCP tool `cad_call`. For `cadforai flatten.surface --json -` send just `params` on stdin.

```json
{
  "op": "flatten.surface",
  "params": {
    "faces": "cylinder.wall",
    "model": "fixture:cylinder:r_mm=10,h_mm=20,kernel=brep"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-07
  },
  "data": {
    "area_mm2": 1256.637,
    "mapping": "cylinder",
    "max_strain_pct": 0,
    "source_area_mm2": 1256.637
  },
  "method": "exact_brep",
  "models": {
    "out": "cylinder-surface@v1"
  },
  "ok": true,
  "op": "flatten.surface@1.0.0",
  "summary": "area_mm2 1256.637, source_area_mm2 1256.637, max_strain_pct 0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 1256.6370614359173 | 0.0012566370614359172 |
| `max_strain_pct` | 0.0 | 1e-06 |

## Verification

- [`tests/ops/flatten/test_surface.py::test_cylinder`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/flatten/test_surface.py)
- [`tests/ops/flatten/test_surface.py::test_patch`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/flatten/test_surface.py)

[Related operations](../capabilities.md#flatten) · [Agent guide](../agent-guide.md) · `cadforai describe flatten.surface --format json`
