# fe.buckling

Linear buckling load factors of a fixed, loaded solid.

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid. |
| `material` | `ProfileRef` | required | material profile (e_mpa, poisson_ratio, yield_mpa or uts_mpa). |
| `fixtures` | `list[str]` | required | faces held fixed. |
| `loads` | `list[dict]` | required | the load to judge, as fe.voxel_static. |
| `n` | `int` | `1` | number of buckling modes. |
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
| `reference_load_n` | n | scalar | sum of the applied load magnitudes |
| `balance_error_ratio` | ratio | scalar | static force and moment imbalance |
| `load_factors` | factor | list | critical load / applied load of the first n modes |
| `critical_load_n` | n | scalar | smallest elastic critical load (first factor x applied load), too high for a short part that yields before |
| `safety_factor` | factor | scalar | yield strength / largest von Mises stress away from the held faces, at the applied load |

## Interpretation

Apply the load the part has to carry. The verdict fails when the first load factor or safety_factor is below 1:
a short column is crushed long before it buckles. Linearized elastic instability for the applied pattern.
Critical force uses the sum of input magnitudes and holds only below the yield strength.
Mode shapes in files.field use unit peak magnitude. Imperfections can lower actual capacity.
Requires compression in the mean stress. General solids use the tetra extra.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PARAM_MISSING`, `E_PROFILE_INVALID`, `E_GEOM_OP_FAILED`, `E_REF_NOT_FOUND`, `E_MODEL_INVALID`, `E_TOO_LARGE`, `E_DEP_MISSING`, `E_UNIT_DIMENSION`, `W_ESTIMATE`.

## Example 1

pi^2 E I / (2 L)^2: d20 x 500 fixed-free = pinned d20 x 1000 column, E 210 GPa, I = pi 20^4 / 64

Pass this object to the MCP tool `cad_call`. For `cadforai fe.buckling --json -` send just `params` on stdin.

```json
{
  "op": "fe.buckling",
  "params": {
    "fixtures": [
      "cylinder.bottom"
    ],
    "loads": [
      {
        "at": "cylinder.top",
        "force_n": [
          0,
          0,
          -1
        ]
      }
    ],
    "material": "material:steel_generic",
    "model": "fixture:cylinder:r_mm=10,h_mm=500,segments=128"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "element_mm": 9.996988186962039,
    "load_factor_rel": 0.03,
    "stress_rel": 0.2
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
        "fe.load_factor",
        "pass",
        16304.3,
        1,
        16303.3
      ],
      [
        "fe.safety_factor",
        "pass",
        74711.4,
        1,
        74710.4
      ]
    ]
  },
  "data": {
    "balance_error_ratio": 0,
    "critical_load_n": 16304.3,
    "elements": 5814,
    "load_factors": [
      16304
    ],
    "mesh_method": "swept_section",
    "mesh_volume_mm3": 157078.5,
    "nodes": 11227,
    "reference_load_n": 1,
    "residual_ratio": 0,
    "safety_factor": 74711,
    "size_mm": 9.997,
    "volume_error_ratio": 0.0003948
  },
  "files": {
    "field": ".cadforai/out/r-<id>-field.npz",
    "field_samples": ".cadforai/out/r-<id>-fe_nodes.json"
  },
  "method": "quadratic_tetrahedra",
  "ok": true,
  "op": "fe.buckling@1.0.0",
  "summary": "PASS load factor 16304; elastic critical load 16304 N; SF 74700",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `critical_load_n` | 16278.0 | 813.9000000000001 |

## Verification

- [`tests/ops/fe/test_continuum.py::test_buckling`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)
- [`tests/ops/fe/test_continuum.py::test_buckling_judges_the_first_load_factor`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)
- [`tests/ops/fe/test_continuum.py::test_a_short_column_is_crushed_before_it_buckles`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)
- [`tests/ops/fe/test_continuum.py::test_an_elastic_critical_load_beyond_the_yield_strength_is_named`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)
- [`tests/ops/fe/test_continuum.py::test_input_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_continuum.py)

[Related operations](../capabilities.md#fe) · [Agent guide](../agent-guide.md) · `cadforai describe fe.buckling --format json`
