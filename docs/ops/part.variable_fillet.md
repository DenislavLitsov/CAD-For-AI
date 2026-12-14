# part.variable_fillet

Round an edge with a radius that varies along it (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `edge` | `EdgeSel` | required | the edge (or chain of tangent edges) to round. |
| `radii_mm` | `list[float] mm` | required | radii spaced evenly from the edge's start to its end (two values: a linear ramp). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the result |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

radii [2, 2] on the 30 mm edge of the 10 x 20 x 30 box removes r^2 (1 - pi/4) L = 25.752, as part.fillet

```json
{
  "expect": {
    "volume_mm3": [
      5974.247779607694,
      1e-06
    ]
  },
  "params": {
    "edge": "box.side[+x]^box.side[+y]",
    "model": "fixture:box:kernel=brep",
    "radii_mm": [
      2,
      2
    ]
  }
}
```

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.variable_fillet --format json`
