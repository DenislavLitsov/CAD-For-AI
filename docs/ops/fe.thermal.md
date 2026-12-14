# fe.thermal

Steady heat conduction with fixed face temperatures and heat fluxes (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid. |
| `material` | `ProfileRef` | required | material profile (conductivity_w_per_m_k). |
| `temps` | `dict[str, float \| str]` | required | face ref -> fixed temperature (degC, or a quantity string). |
| `flux` | `list[dict]` | `[]` | {"at": ref, "w": total} or {"at": ref, "w_per_mm2": q} heat inputs. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `heat_flow_w` | w | scalar | heat flowing from the hot to the cold faces |
| `max_temp_degc` | degc | scalar | highest temperature |
| `min_temp_degc` | degc | scalar | lowest temperature |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

k A dT / L = 167 W/(m K) x 1e-4 m2 x 100 K / 0.1 m = 16.7 W with a linear profile (al6061 k 167)

```json
{
  "expect": {
    "heat_flow_w": [
      16.7,
      0.02
    ],
    "max_temp_degc": [
      100.0,
      0.001
    ]
  },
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

[Related operations](../capabilities.md#fe) · [Agent guide](../agent-guide.md) · `cadforai describe fe.thermal --format json`
