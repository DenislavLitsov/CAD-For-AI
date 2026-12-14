# fe.tet_static

Static stress and deflection on a tetrahedral mesh of the exact solid (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid (B-rep preferred: curved faces meshed to size). |
| `material` | `ProfileRef` | required | material profile (e_mpa, poisson_ratio, yield_mpa). |
| `fixtures` | `list[str]` | required | faces held fixed. |
| `loads` | `list[dict]` | required | {"at": ref, "force_n": [x, y, z]} or {"at": ref, "pressure_mpa": p}, as fe.voxel_static. |
| `size_mm` | `float mm >0 \| None` | `null` | target element size (default: thinnest wall / 3). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `max_disp_mm` | mm | scalar | largest displacement magnitude |
| `max_von_mises_mpa` | mpa | scalar | largest von Mises stress |
| `safety_factor` | factor | scalar | yield / largest von Mises stress |

## Interpretation

Quadratic tetrahedra resolve curved faces and fillets without the voxel stair steps of fe.voxel_static.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

F L^3 / (3 E I) = 10 x 100^3 / (3 x 2000 x 10^4/12) = 2.000 mm (asa: E 2000 MPa)

```json
{
  "expect": {
    "max_disp_mm": [
      2.0,
      0.02
    ]
  },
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

[Related operations](../capabilities.md#fe) · [Agent guide](../agent-guide.md) · `cadforai describe fe.tet_static --format json`
