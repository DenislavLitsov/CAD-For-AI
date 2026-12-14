# opt.topology

Topology optimisation of a design space under loads at a target volume ratio.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the design space. |
| `fixtures` | `list[str]` | required | faces held fixed (selectors). |
| `loads` | `list[dict]` | required | loads as {"faces": selector, "force_n": [x, y, z]}. |
| `volume_ratio` | `float ratio` | required | target volume over the design space volume. |
| `material` | `ProfileRef` | required | material profile (e_mpa, poisson_ratio). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_ratio` | ratio | scalar | volume of the result over the design space |
| `compliance_j` | j | scalar | compliance (work of the loads) of the result |

## Interpretation

Produces the optimised mesh. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a cantilever block optimised at volume ratio 0.4 meets the volume constraint: 0.4 +- 1 %

```json
{
  "expect": {
    "volume_ratio": [
      0.4,
      0.01
    ]
  },
  "params": {
    "fixtures": [
      "faces(min=x)"
    ],
    "loads": [
      {
        "faces": "faces(max=x)",
        "force_n": [
          0,
          0,
          -100
        ]
      }
    ],
    "material": "material:steel_generic",
    "model": "fixture:box:x_mm=100,y_mm=20,z_mm=10",
    "volume_ratio": 0.4
  }
}
```

[Related operations](../capabilities.md#opt) · [Agent guide](../agent-guide.md) · `cadforai describe opt.topology --format json`
