# fe.voxel_static

Static stress, deflection and safety factor of a part on voxels (model or printed beads).

**Stable** · version 1.5.0

Accepted model kinds include brep, mesh, asm.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ref(brep\|mesh\|asm)` | required | the part (assembly: refs <part>/<selector> of one part). |
| `fixtures` | `list[EntitySel \| dict]` | `[]` | refs held in xyz, or {"at": ref, "dofs": "z"} (roller). |
| `loads` | `list[dict]` | `[]` | {"at": ref, "force_n": [x, y, z]} or {"at": ref, "pressure_mpa": p}. |
| `mode` | `model\|printed` | `"model"` | model (z = print direction) or printed (toolpath beads). |
| `toolpath` | `ToolpathIn \| None` | `null` | the toolpath (mode=printed). |
| `material` | `ProfileRef` | `"material:pla"` | material profile. |
| `voxel_mm` | `float mm >0 \| None` | `null` | voxel edge (default: thinnest wall / 6). |
| `infill` | `solid\|homogenised` | `"solid"` | homogenised: soft core under the printer's shells. |
| `avg_radius_vox` | `float vox >0` | `1.0` | patch radius of peak stresses (voxels). |
| `max_dofs` | `int` | `1500000` | DOF cap (about 1 KB each). |
| `from_intents` | `bool` | `true` | use intents when not given. |
| `max_snap_mm` | `float mm >=0 \| None` | `null` | largest point or vertex offset to a voxel surface node. Default 1.5 voxel edges, plus 0.6 mm in printed mode. |
| `compare_voxel_mm` | `float mm >0 \| None` | `null` | optional second, coarser edge. Supply a smaller explicit voxel_mm for the primary solve. |
| `grid_tolerance_ratio` | `float ratio >=0 <=1 \| None` | `null` | optional maximum allowed response change, e.g. 0.05 for five percent. Requires both grids. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `safety_factor` | factor | scalar | 1 / utilisation_ratio |
| `max_disp_mm` | mm | scalar | largest displacement magnitude of a node. Read all vectors from files.field. |
| `max_disp_ratio` | ratio | scalar | largest displacement divided by the largest model extent |
| `max_von_mises_mpa` | mpa | scalar | largest von Mises stress (surface patches). See files.field_samples for registered node positions and values. |
| `stiffness_n_per_mm` | n_per_mm | scalar | \|F\|^2 / (f . u): net load over the deflection along it |
| `utilisation_ratio` | ratio | scalar | max(von Mises / yield, interlayer tension / bond strength) |
| `max_interlayer_tension_mpa` | mpa | scalar | largest tension across print layers (sigma_zz >= 0) |
| `reaction_balance_ratio` | ratio | scalar | residual force magnitude / sum of applied nodal force magnitudes |
| `moment_balance_ratio` | ratio | scalar | residual moment magnitude / (force scale x largest grid span) |
| `applied_force_n` | n | vec3 | net applied force in solver coordinates |
| `reaction_force_n` | n | vec3 | total support reaction force |
| `balance_origin_mm` | mm | vec3 | centre of the node bounds used for both moments |
| `applied_moment_nmm` | nmm | vec3 | net applied moment about balance_origin_mm |
| `reaction_moment_nmm` | nmm | vec3 | net support moment about balance_origin_mm |
| `fixture_reactions` | table | table | per-support reactions, moments and shared constraints |
| `load_resultants` | table | table | per-load applied force, moment and directly supported share |
| `shared_fixture_dofs` | count | scalar | constrained components shared by two or more fixtures |
| `max_point_snap_mm` | mm | scalar | largest point or vertex distance to a selected surface node |
| `force_scale_n` | n | scalar | sum of nodal force magnitudes for normalising residuals |
| `balance_span_mm` | mm | scalar | largest extent of the finite element node bounds |
| `strain_energy_nmm` | nmm | scalar | elastic energy for a linear ramp from zero load |
| `voxel_mm` | mm | scalar | actual voxel edge used for this solve |
| `elements` | count | scalar | solid elements in the solved mesh |
| `dofs` | count | scalar | degrees of freedom solved |
| `iterations` | count | scalar | conjugate-gradient iterations (0: direct solve) |
| `converged` | bool | scalar | the solve reached its tolerance |
| `comparison_voxel_mm` | mm | scalar | actual voxel edge used for an optional coarser solve |
| `comparison_dofs` | count | scalar | degrees of freedom solved on the coarser grid |
| `comparison_verdict` | enum | scalar | coarser grid verdict before comparing resolutions |
| `grid_comparison` | table | table | coarse and fine values and relative changes using the larger magnitude |
| `max_grid_change_ratio` | ratio | scalar | largest observed relative response change between the two grids |
| `grid_sensitive_metric` | str | scalar | response with largest relative change |
| `grid_within_tolerance` | bool | scalar | all compared response changes within the supplied limit |
| `grid_tolerance_ratio` | ratio | scalar | requested maximum relative change, absent without a limit |

## Interpretation

Estimates. Supports, point loads and sharp corners can be singular. Use cad_show for
fixture_reactions, load_resultants and grid_comparison. Grid agreement cannot certify strength.

[Diagnostics](../errors.md) include `E_FE_DISCONNECTED`, `E_FE_NOT_CONVERGED`, `E_FE_EQUILIBRIUM`, `E_TOO_LARGE`, `E_PARAM_MISSING`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_REF_NOT_FOUND`, `E_TWIN_REGISTRATION`, `FE_HOTSPOT`.

## Example 1

For a 100 x 10 x 10 mm PLA cantilever with E = 3500 MPa and 10 N at the tip, F L^3 / (3 E I) = 1.143 mm. files.field_samples gives undeformed node positions, von Mises stress and displacement magnitudes. Use files.field for the complete solution. Sample colors cannot establish a safety margin.

Pass this object to the MCP tool `cad_call`. For `cadforai fe.voxel_static --json -` send just `params` on stdin.

```json
{
  "op": "fe.voxel_static",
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
    "material": "material:pla",
    "model": "fixture:box:x_mm=100,y_mm=10,z_mm=10",
    "voxel_mm": 2.5
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 0.03,
    "stress_rel": 0.5,
    "stress_sensitivity": 1.009,
    "voxel_mm": 2.5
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
        9.7455,
        1,
        8.7455
      ]
    ]
  },
  "data": {
    "applied_force_n": [
      0,
      0,
      -10
    ],
    "applied_moment_nmm": [
      0,
      500,
      0
    ],
    "balance_origin_mm": [
      0,
      0,
      5
    ],
    "balance_span_mm": 100,
    "converged": true,
    "dofs": 3075,
    "elements": 640,
    "force_scale_n": 10,
    "iterations": 0,
    "max_disp_mm": 1.139,
    "max_disp_ratio": 0.0114,
    "max_interlayer_tension_mpa": 2.47,
    "max_point_snap_mm": null,
    "max_von_mises_mpa": 5.64,
    "moment_balance_ratio": 0,
    "reaction_balance_ratio": 0,
    "reaction_force_n": [
      0,
      0,
      10
    ],
    "reaction_moment_nmm": [
      0,
      -500,
      0
    ],
    "safety_factor": 9.745,
    "shared_fixture_dofs": 0,
    "stiffness_n_per_mm": 8.8,
    "strain_energy_nmm": 5.68,
    "utilisation_ratio": 0.1026,
    "voxel_mm": 2.5
  },
  "files": {
    "field": ".cadforai/out/r-<id>-fe_field.npz",
    "field_samples": ".cadforai/out/r-<id>-fe_nodes.json"
  },
  "findings": {
    "n": 1,
    "top": [
      {
        "at": [
          -45,
          0,
          10
        ],
        "code": "FE_HOTSPOT",
        "count": 2,
        "extent": [
          -45,
          0,
          0,
          -45,
          0,
          10
        ],
        "hint": "von Mises 5.64 of 55 MPa; a support: depends on voxel_mm",
        "limit": 55,
        "ref": "box.top",
        "sev": "info",
        "size": 0.1026,
        "unit": "mpa",
        "value": 5.64
      }
    ]
  },
  "method": "voxel",
  "more": [
    "data.fixture_reactions",
    "data.load_resultants"
  ],
  "ok": true,
  "op": "fe.voxel_static@1.5.0",
  "summary": "PASS SF 9.75 at box.top; max disp 1.139 mm (low resolution, estimate)",
  "verdict": "pass",
  "warn": [
    {
      "code": "W_LOW_RESOLUTION",
      "msg": "the peak at box.top sits at a support: singular, it grows as voxel_mm shrinks (stress_rel 0.5); compare variants at one voxel_mm"
    },
    {
      "code": "W_ESTIMATE",
      "msg": "voxel FE: compare variants; material spread 0.3; model z taken as the print direction (interlayer term)"
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `max_disp_mm` | 1.143 | 0.04 |
| `stiffness_n_per_mm` | 8.75 | 0.3 |
| `shared_fixture_dofs` | 0 | 0 |
| `reaction_balance_ratio` | 0 | 1e-06 |
| `moment_balance_ratio` | 0 | 1e-06 |

## Example 2

The linear solves converge but the refinement changes a response by more than 0.1 percent.

Pass this object to the MCP tool `cad_call`. For `cadforai fe.voxel_static --json -` send just `params` on stdin.

```json
{
  "op": "fe.voxel_static",
  "params": {
    "compare_voxel_mm": 2,
    "fixtures": [
      "box.side[-x]"
    ],
    "grid_tolerance_ratio": 0.001,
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
    "model": "fixture:box:x_mm=20,y_mm=8,z_mm=8",
    "voxel_mm": 1
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `comparison_voxel_mm` | 2 | 1e-08 |
| `elements` | 1280 | 0 |
| `grid_within_tolerance` | False | 0 |

## Verification

- [`tests/ops/fe/test_voxel_static.py::test_axial_bar`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_voxel_static.py::test_cantilever`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_voxel_static.py::test_kt_hole`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_voxel_static.py::test_kt_semicircular_edge_notches`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_voxel_static.py::test_lame_tube_peak_converges`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_voxel_static.py::test_printed_bar_along_z`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_voxel_static.py::test_printed_beads_along_versus_across`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_voxel_static.py::test_printed_half_overlapping_layers_series_springs`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_voxel_static.py::test_printed_hollow_neck_area_ratio`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_voxel_static.py::test_reactions_balance`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_supports.py::test_two_supports_match_force_and_lever_balance`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_supports.py)
- [`tests/ops/fe/test_supports.py::test_overlapping_constraints_report_ambiguous_reactions_only_once`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_supports.py)
- [`tests/ops/fe/test_supports.py::test_distant_coordinate_rejected_instead_of_snap_to_an_unrelated_corner`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_supports.py)
- [`tests/ops/fe/test_voxel_static.py::test_couple_and_nearly_opposed_loads`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_voxel_static.py::test_cantilever_grid_refinement_and_load_scaling`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_voxel_static.py::test_two_grid_comparison_keeps_fine_field`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_voxel_static.py::test_grid_change_is_separate_from_solver_convergence`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_voxel_static.py::test_unfixed_body_raises_disconnected`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)
- [`tests/ops/fe/test_voxel_static.py::test_dof_cap_raises_too_large`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/fe/test_voxel_static.py)

[Related operations](../capabilities.md#fe) · [Agent guide](../agent-guide.md) · `cadforai describe fe.voxel_static --format json`
