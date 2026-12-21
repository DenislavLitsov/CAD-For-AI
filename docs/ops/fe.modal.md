# fe.modal

Natural frequencies and mode shapes of a fixed solid.

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | solid to analyse. |
| `material` | `ProfileRef` | required | material profile (e_mpa, poisson_ratio, density_g_cm3). |
| `fixtures` | `list[str]` | required | faces held fixed. |
| `n` | `int` | `6` | number of modes. |
| `size_mm` | `float mm >0 \| None` | `null` | target element size, default half the estimated thin section. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `size_mm` | mm | scalar | requested element size |
| `elements` | count | scalar | number of quadratic tetrahedra |
| `nodes` | count | scalar | volume mesh nodes |
| `mesh_method` | enum | scalar | swept_section or netgen |
| `mesh_volume_mm3` | mm3 | scalar | integrated mesh volume |
| `volume_error_ratio` | ratio | scalar | volume difference relative to source tessellation |
| `residual_ratio` | ratio | scalar | relative numerical residual |
| `freqs_hz` | hz | list | first n natural frequencies |
| `mass_g` | g | scalar | model mass |

## Interpretation

Fixed, isotropic solid with consistent mass. No damping, contact or preload.
files.field contains modes normalized to unit peak displacement. Refine size_mm and compare frequencies.
Install the tetra extra for general solids.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PARAM_MISSING`, `E_PROFILE_INVALID`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_MODEL_INVALID`, `E_TOO_LARGE`, `E_DEP_MISSING`, `E_UNIT_DIMENSION`, `W_ESTIMATE`.

## Example 1

1.875^2/(2 pi) sqrt(E I/(rho A L^4)), E 210 GPa, rho 7.85 g/cm3, I = 10*5^3/12, A = 50, L = 100

Pass this object to the MCP tool `cad_call`. For `cadforai fe.modal --json -` send just `params` on stdin.

```json
{
  "op": "fe.modal",
  "params": {
    "fixtures": [
      "faces(min=x)"
    ],
    "material": "material:steel_generic",
    "model": "fixture:box:x_mm=100,y_mm=10,z_mm=5",
    "n": 1
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "element_mm": 2.5
  },
  "data": {
    "elements": 1920,
    "freqs_hz": [
      419.28
    ],
    "mass_g": 39.25,
    "mesh_method": "swept_section",
    "mesh_volume_mm3": 5000,
    "nodes": 3645,
    "residual_ratio": 0,
    "size_mm": 2.5,
    "volume_error_ratio": 0
  },
  "files": {
    "field": ".cadforai/out/r-<id>-field.npz",
    "field_samples": ".cadforai/out/r-<id>-fe_nodes.json"
  },
  "method": "quadratic_tetrahedra",
  "ok": true,
  "op": "fe.modal@1.0.0",
  "summary": "freqs_hz (419.28), mass_g 39.25, size_mm 2.5"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `freqs_hz[0]` | 417.8 | 12.534 |

## Verification

- [`tests/ops/fe/test_continuum.py::test_modal`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)
- [`tests/ops/fe/test_continuum.py::test_input_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)

[Related operations](../capabilities.md#fe) · [Agent guide](../agent-guide.md) · `cadforai describe fe.modal --format json`
