# measure.stability

Whether a part or assembly stands on a flat floor, and the tilt that tips it over.

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh, asm.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn \| AsmIn` | required | a B-rep, a mesh or an assembly (parts at the pose). |
| `up` | `Dir3` | `"+z"` | upward normal of the floor. |
| `pose` | `dict[str, float \| str]` | `{}` | assembly joint values; home pose when empty. |
| `material` | `ProfileRef \| None` | `null` | material profile (assembly parts without their own). |
| `density_g_cm3` | `float g_cm3 \| None` | `null` | density instead of a material. |

Choose at most one of `material`, `density_g_cm3`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `stable` | bool | scalar | the centre of mass projects strictly inside the support polygon |
| `tip_angle_deg` | deg | scalar | smallest tilt that tips it over (negative: already beyond) |
| `tip_edge_mm` | mm | vec3 | midpoint of the support edge it tips over |
| `com_mm` | mm | vec3 | centre of mass |
| `com_height_mm` | mm | scalar | height of the centre of mass above the floor |
| `support_area_mm2` | mm2 | scalar | area of the support polygon (convex hull of the contact patch) |

## Interpretation

Support: hull of the contacts within 0.01 mm of the floor (B-reps: flat faces and exact lowest points; a
sphere is a point: not stable, angle 0). tip_angle_deg = atan(COM to nearest support edge / COM height),
negative once it tips.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai measure.stability --json -` send just `params` on stdin.

```json
{
  "op": "measure.stability",
  "params": {
    "model": "fixture:box:x_mm=20,y_mm=20,z_mm=30"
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
    "com_height_mm": 15,
    "com_mm": [
      0,
      0,
      15
    ],
    "stable": true,
    "support_area_mm2": 400,
    "tip_angle_deg": 33.69,
    "tip_edge_mm": [
      10,
      0,
      0
    ]
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.stability@1.0.0",
  "summary": "stable: tips at 33.69 deg over (10, 0, 0) mm, CoM height 15 mm"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `tip_angle_deg` | 33.690068 | 1e-05 |
| `stable` | True | 0 |

## Verification

- [`tests/ops/measure/test_stability.py::test_box_on_its_base`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_stability.py)
- [`tests/ops/measure/test_stability.py::test_overhanging_arm_falls`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_stability.py)
- [`tests/ops/measure/test_stability.py::test_up_direction_and_brep`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_stability.py)
- [`tests/ops/measure/test_stability.py::test_assembly_materials_shift_the_com`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_stability.py)
- [`tests/ops/measure/test_stability.py::test_curved_contacts_are_points_and_lines`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_stability.py)
- [`tests/ops/measure/test_stability.py::test_brep_contacts_are_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_stability.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.stability --format json`
