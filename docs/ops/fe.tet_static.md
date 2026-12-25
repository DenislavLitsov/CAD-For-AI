# fe.tet_static

Static stress and deflection on a tetrahedral mesh of the exact solid.

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid (B-rep preferred: curved faces meshed to size). |
| `material` | `ProfileRef` | required | material profile (e_mpa, poisson_ratio, yield_mpa). |
| `fixtures` | `list[str]` | required | faces held fixed. |
| `loads` | `list[dict]` | required | {"at": ref, "force_n": [x, y, z]} or {"at": ref, "pressure_mpa": p}, as fe.voxel_static. |
| `size_mm` | `float mm >0 \| None` | `null` | target element size (default: thinnest wall / 3). Holes and fillets with a smaller radius need less. |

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
| `applied_force_n` | n | vec3 | total applied load |
| `reaction_force_n` | n | vec3 | net support reaction |
| `strain_energy_nmm` | nmm | scalar | elastic strain energy |
| `balance_error_ratio` | ratio | scalar | larger normalized force or moment imbalance |
| `peak_at_mm` | mm | vec3 | integration point of peak von Mises stress |
| `max_disp_at_mm` | mm | vec3 | node of largest displacement |
| `max_disp_mm` | mm | scalar | largest displacement magnitude |
| `max_von_mises_mpa` | mpa | scalar | largest von Mises stress |
| `safety_factor` | factor | scalar | yield / largest von Mises stress |

## Interpretation

The verdict compares the safety factor with 1 by the rule of fe.voxel_static. Coarse elements read the stress at
small holes and fillets too low, and accuracy.stress_rel allows for that. A warning says why a factor is
too uncertain to pass and which one is enough. Stress maxima at restraints and sharp inner corners are singular.
Isotropic small-strain solid. Check mesh_volume_mm3 and residual_ratio at a second size_mm.
files.field contains nodal displacements.
General solids use the tetra extra. Check sensitivity to size_mm.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PARAM_MISSING`, `E_PROFILE_INVALID`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_MODEL_INVALID`, `E_TOO_LARGE`, `E_DEP_MISSING`, `E_UNIT_DIMENSION`, `W_ESTIMATE`, `W_FE_LARGE_DISPLACEMENT`, `W_LOW_RESOLUTION`.

## Example 1

F L^3 / (3 E I) = 10 x 100^3 / (3 x 2000 x 10^4/12) = 2.000 mm (asa: E 2000 MPa)

Pass this object to the MCP tool `cad_call`. For `cadforai fe.tet_static --json -` send just `params` on stdin.

```json
{
  "op": "fe.tet_static",
  "params": {
    "fixtures": [
      "box.side[-x]"
    ],
    "loads": [
      {
        "at": "box.side[+x]",
        "force_n": [
          0,
          0,
          -10
        ]
      }
    ],
    "material": "material:asa",
    "model": "fixture:box:x_mm=100,y_mm=10,z_mm=10"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "element_mm": 3.3333333333333335,
    "stress_rel": 0.5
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
        "fe.safety_factor",
        "pass",
        8.19035,
        1,
        7.19035
      ]
    ]
  },
  "data": {
    "applied_force_n": [
      0,
      0,
      -10
    ],
    "balance_error_ratio": 0,
    "elements": 1620,
    "max_disp_at_mm": [
      50,
      1.667,
      10
    ],
    "max_disp_mm": 1.997,
    "max_von_mises_mpa": 5.494,
    "mesh_method": "swept_section",
    "mesh_volume_mm3": 10000,
    "nodes": 2989,
    "peak_at_mm": [
      -47.588,
      -3.049,
      0.461
    ],
    "reaction_force_n": [
      0,
      0,
      10
    ],
    "residual_ratio": 0,
    "safety_factor": 8.19,
    "size_mm": 3.333,
    "strain_energy_nmm": 9.955,
    "volume_error_ratio": 0
  },
  "files": {
    "field": ".cadforai/out/r-<id>-field.npz",
    "field_samples": ".cadforai/out/r-<id>-fe_nodes.json"
  },
  "method": "quadratic_tetrahedra",
  "ok": true,
  "op": "fe.tet_static@1.0.0",
  "summary": "PASS SF 8.19; max disp 1.997 mm; peak 5.494 MPa",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `max_disp_mm` | 2.0 | 0.04 |

## Verification

- [`tests/ops/fe/test_continuum.py::test_tet_static`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)
- [`tests/ops/fe/test_continuum.py::test_tet_static_judges_the_safety_factor`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)
- [`tests/ops/fe/test_continuum.py::test_the_stated_accuracy_covers_what_coarse_elements_miss`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)
- [`tests/ops/fe/test_continuum.py::test_the_peak_at_a_sharp_inner_corner_is_as_uncertain_as_in_the_voxel_solver`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)
- [`tests/ops/fe/test_continuum.py::test_input_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)

[Related operations](../capabilities.md#fe) · [Agent guide](../agent-guide.md) · `cadforai describe fe.tet_static --format json`
