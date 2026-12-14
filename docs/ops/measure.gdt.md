# measure.gdt

Evaluate a GD&T feature control frame (flatness, parallelism, position) on a solid.

**Reserved interface. A provider is required before this operation can run.** · version 0.1.0

Accepted model kinds include brep, mesh.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid whose faces the frame controls. |
| `frame` | `dict` | required | {"type": "flatness" \| "parallelism" \| "position" \| ..., "target": selector, "tol_mm": ..., "datums"}. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `value_mm` | mm | scalar | the measured tolerance zone: e.g. flatness = max - min distance to the best plane |
| `ok` | bool | scalar | value_mm within the frame's tolerance (tol_mm) |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

the top face of the 10 x 20 x 30 box is planar: every point lies on its best plane, so max minus min distance to the best plane is 0.000 (within tol_mm 0.01: ok)

```json
{
  "expect": {
    "ok": [
      true,
      0.0
    ],
    "value_mm": [
      0.0,
      1e-09
    ]
  },
  "params": {
    "frame": {
      "target": "box.top",
      "tol_mm": 0.01,
      "type": "flatness"
    },
    "model": "fixture:box"
  }
}
```

a nominally flat ring with a 0.05 mm rise: the torus R 20, r 0.025 resting on z = 0 fills 0 <= z <= 2 r = 0.05; the best plane is z = 0.025 and the points lie -0.025 .. +0.025 from it, so max minus min distance = 0.050 (> tol_mm 0.01: not ok); relative tolerance 1e-3 for the polygonal tube

```json
{
  "expect": {
    "ok": [
      false,
      0.0
    ],
    "value_mm": [
      0.05,
      0.001
    ]
  },
  "params": {
    "frame": {
      "target": "all",
      "tol_mm": 0.01,
      "type": "flatness"
    },
    "model": "fixture:torus:major_mm=20,minor_mm=0.025"
  }
}
```

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.gdt --format json`
