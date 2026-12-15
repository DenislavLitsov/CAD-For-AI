# measure.mass

Mass, centre of mass, inertia tensor and principal axes from a material or a density.

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh, asm.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn \| AsmIn` | required | a B-rep, a mesh or an assembly (parts at the pose, with their own materials). |
| `material` | `ProfileRef \| None` | `null` | material profile with density_g_cm3 (assembly parts without a material use it). |
| `density_g_cm3` | `float g_cm3 \| None` | `null` | density instead of a material profile. |
| `pose` | `dict[str, float \| str]` | `{}` | assembly joint values (number in the joint's unit or "30deg"); home pose when empty. |

Choose at most one of `material`, `density_g_cm3`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `mass_g` | g | scalar | mass (volume x density) |
| `volume_mm3` | mm3 | scalar | volume of the solids |
| `density_g_cm3` | g_cm3 | scalar | density used (assemblies: mass / volume) |
| `com_mm` | mm | vec3 | centre of mass |
| `inertia_com_g_mm2` | g_mm2 | mat3 | inertia tensor about the centre of mass (products negative) |
| `principal_g_mm2` | g_mm2 | vec3 | principal moments, ascending |
| `principal_axes` | factor | mat3 | principal axes as rows (largest component positive) |
| `gyration_mm` | mm | vec3 | radii of gyration about the principal axes |
| `degenerate` | count | list | index pairs of equal principal moments (their axes are not unique) |
| `parts` | table | table | assemblies: part, material, mass_g |

## Interpretation

Exact on B-reps, polygon-exact on meshes; parts combine by the parallel-axis theorem. Products of inertia
are negative in the tensor, principal moments ascend, equal ones are listed in degenerate.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai measure.mass --json -` send just `params` on stdin.

```json
{
  "op": "measure.mass",
  "params": {
    "material": "material:pla",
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
    "com_mm": [
      0,
      0,
      5
    ],
    "degenerate": [
      [
        0,
        1
      ],
      [
        0,
        2
      ],
      [
        1,
        2
      ]
    ],
    "density_g_cm3": 1.24,
    "gyration_mm": [
      4.082,
      4.082,
      4.082
    ],
    "inertia_com_g_mm2": [
      [
        20.67,
        0,
        0
      ],
      [
        0,
        20.67,
        0
      ],
      [
        0,
        0,
        20.67
      ]
    ],
    "mass_g": 1.24,
    "principal_axes": [
      [
        1,
        0,
        0
      ],
      [
        0,
        1,
        0
      ],
      [
        0,
        0,
        1
      ]
    ],
    "principal_g_mm2": [
      20.67,
      20.67,
      20.67
    ],
    "volume_mm3": 1000
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.mass@1.0.0",
  "summary": "mass 1.24 g (pla 1.24 g/cm3), volume 1000 mm3, CoM (0, 0, 5) mm"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `mass_g` | 1.24 | 1e-06 |
| `volume_mm3` | 1000.0 | 1e-06 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai measure.mass --json -` send just `params` on stdin.

```json
{
  "op": "measure.mass",
  "params": {
    "density_g_cm3": 7.85,
    "model": "fixture:box"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `mass_g` | 47.1 | 1e-06 |

## Example 3

the PLA base contributes 19.84 g and the PETG lid contributes 8.128 g

Pass this object to the MCP tool `cad_call`. For `cadforai measure.mass --json -` send just `params` on stdin.

```json
{
  "op": "measure.mass",
  "params": {
    "model": "fixture:asm_hinge"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `mass_g` | 27.968 | 1e-06 |
| `volume_mm3` | 22400.0 | 1e-06 |

## Verification

- [`tests/ops/measure/test_mass.py::test_cube_mass_and_inertia`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_mass.py)
- [`tests/ops/measure/test_mass.py::test_cylinder_brep_pla`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_mass.py)
- [`tests/ops/measure/test_mass.py::test_cylinder_mesh_polygon_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_mass.py)
- [`tests/ops/measure/test_mass.py::test_bracket_al6061`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_mass.py)
- [`tests/ops/measure/test_mass.py::test_two_cube_assembly_parallel_axis`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_mass.py)
- [`tests/ops/measure/test_mass.py::test_open_and_inside_out_breps_are_invalid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_mass.py)
- [`tests/ops/measure/test_mass.py::test_degenerate_within_declared_accuracy`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_mass.py)
- [`tests/ops/measure/test_mass.py::test_units_assumed_warns_on_every_measurement`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_mass.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.mass --format json`
