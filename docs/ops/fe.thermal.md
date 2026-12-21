# fe.thermal

Steady heat conduction with fixed face temperatures and heat fluxes.

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid. |
| `material` | `ProfileRef` | required | material profile (conductivity_w_per_m_k). |
| `temps` | `dict[str, float \| str]` | required | face ref -> fixed temperature (degC, or a quantity string). |
| `flux` | `list[dict]` | `[]` | {"at": ref, "w": total} or {"at": ref, "w_per_mm2": q} heat inputs. |
| `size_mm` | `float mm >0 \| None` | `null` | target element size, default one third of the thin section. |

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
| `applied_heat_w` | w | scalar | net heat supplied by explicit fluxes |
| `reaction_heat_w` | w | scalar | net heat supplied by temperature boundaries |
| `heat_flow_w` | w | scalar | heat flowing from the hot to the cold faces |
| `max_temp_degc` | degc | scalar | highest temperature |
| `min_temp_degc` | degc | scalar | lowest temperature |

## Interpretation

Unspecified boundaries are insulated. Positive flux adds heat. Conductivity is constant.
files.field contains node locations, temperature and heat input. Check heat balance and mesh refinement.
Install the tetra extra for general solids.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PARAM_MISSING`, `E_PROFILE_INVALID`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_MODEL_INVALID`, `E_TOO_LARGE`, `E_DEP_MISSING`, `E_UNIT_DIMENSION`, `W_ESTIMATE`.

## Example 1

k A dT / L = 167 W/(m K) x 1e-4 m2 x 100 K / 0.1 m = 16.7 W with a linear profile (al6061 k 167)

Pass this object to the MCP tool `cad_call`. For `cadforai fe.thermal --json -` send just `params` on stdin.

```json
{
  "op": "fe.thermal",
  "params": {
    "material": "material:al6061",
    "model": "fixture:box:x_mm=100,y_mm=10,z_mm=10",
    "temps": {
      "box.side[+x]": 0.0,
      "box.side[-x]": 100.0
    }
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "element_mm": 3.3333333333333335
  },
  "data": {
    "applied_heat_w": 0,
    "elements": 1620,
    "heat_flow_w": 16.7,
    "max_temp_degc": 100,
    "mesh_method": "swept_section",
    "mesh_volume_mm3": 10000,
    "min_temp_degc": 0,
    "nodes": 2989,
    "reaction_heat_w": 0,
    "residual_ratio": 0,
    "size_mm": 3.333,
    "volume_error_ratio": 0
  },
  "files": {
    "field": ".cadforai/out/r-<id>-field.npz",
    "field_samples": ".cadforai/out/r-<id>-fe_nodes.json"
  },
  "method": "quadratic_tetrahedra",
  "ok": true,
  "op": "fe.thermal@1.0.0",
  "summary": "heat_flow_w 16.7, max_temp_degc 100, min_temp_degc 0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `heat_flow_w` | 16.7 | 0.334 |
| `max_temp_degc` | 100.0 | 0.1 |

## Verification

- [`tests/ops/fe/test_continuum.py::test_thermal`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)
- [`tests/ops/fe/test_continuum.py::test_input_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)

[Related operations](../capabilities.md#fe) · [Agent guide](../agent-guide.md) · `cadforai describe fe.thermal --format json`
