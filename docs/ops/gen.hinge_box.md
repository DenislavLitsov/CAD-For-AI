# gen.hinge_box

A print-in-place box whose lid turns on a print.pip_hinge (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `inner_mm` | `tuple[float, float, float] mm` | required | inner space x, y, z. |
| `wall_mm` | `float mm >0` | `2.0` | wall, floor and lid thickness. |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | printer profile (pip fits). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `outer_mm` | mm | vec3 | outer size x, y, z |
| `range_max_deg` | deg | scalar | how far the lid opens |

## Interpretation

Returns models.base and models.lid printed in place, the hinge's intents (clearance = fit.pip_radial_mm less
the facet loss and 0.002 mm, as print.pip_hinge writes it) and its joint.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

outer = inner + 2 wall; the hinge's clearance intent is print.pip_hinge's guaranteed gap: the printer's fit.pip_radial_mm less the pins' facet loss and 0.002 mm

```json
{
  "expect": {
    "outer_mm[0]": [
      54.0,
      1e-09
    ],
    "outer_mm[1]": [
      34.0,
      1e-09
    ],
    "outer_mm[2]": [
      24.0,
      1e-09
    ]
  },
  "params": {
    "inner_mm": [
      50,
      30,
      20
    ],
    "wall_mm": 2.0
  }
}
```

[Related operations](../capabilities.md#gen) · [Agent guide](../agent-guide.md) · `cadforai describe gen.hinge_box --format json`
