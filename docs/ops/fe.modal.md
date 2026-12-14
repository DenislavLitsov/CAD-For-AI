# fe.modal

Natural frequencies and mode shapes of a fixed solid (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | solid to analyse. |
| `material` | `ProfileRef` | required | material profile (e_mpa, poisson_ratio, density_g_cm3). |
| `fixtures` | `list[str]` | required | faces held fixed. |
| `n` | `int` | `6` | number of modes. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `freqs_hz` | hz | list | first n natural frequencies |
| `mass_g` | g | scalar | model mass |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

1.875^2/(2 pi) sqrt(E I/(rho A L^4)), E 210 GPa, rho 7.85 g/cm3, I = 10*5^3/12, A = 50, L = 100

```json
{
  "expect": {
    "freqs_hz[0]": [
      417.8,
      0.03
    ]
  },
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

[Related operations](../capabilities.md#fe) · [Agent guide](../agent-guide.md) · `cadforai describe fe.modal --format json`
