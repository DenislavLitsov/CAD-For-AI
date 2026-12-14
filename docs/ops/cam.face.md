# cam.face

Facing toolpath over the top face of a part: parallel passes at a stepover.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `toolpath`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the part or stock whose top face is faced. |
| `tool` | `ProfileRef` | required | tool profile (tool:<id>: d_mm, type). |
| `stepover_mm` | `float mm >0` | required | distance between neighbouring passes (at most the tool diameter). |
| `depth_mm` | `float mm >0` | required | material removed from the top. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `passes` | count | scalar | facing passes across the top face |
| `coverage_ratio` | ratio | scalar | fraction of the top face the tool sweeps |

## Interpretation

Produces a toolpath model (header process cnc). Reserved contract: plugins implement it.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a 50 mm wide face at a 5 mm stepover takes 50 / 5 = 10 passes; a d6 tool covers it fully

```json
{
  "expect": {
    "coverage_ratio": [
      1.0,
      1e-09
    ],
    "passes": [
      10,
      0.0
    ]
  },
  "params": {
    "depth_mm": 0.5,
    "model": "fixture:box:x_mm=50,y_mm=50,z_mm=10",
    "stepover_mm": 5,
    "tool": "tool:endmill_6"
  }
}
```

[Related operations](../capabilities.md#cam) · [Agent guide](../agent-guide.md) · `cadforai describe cam.face --format json`
