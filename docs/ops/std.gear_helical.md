# std.gear_helical

Make a helical gear from its normal module and helix angle (planned).

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `any`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `module_mm` | `float mm >0` | required | normal module. |
| `teeth` | `int` | required | tooth count. |
| `helix_deg` | `float deg` | required | signed helix angle at the pitch cylinder. |
| `width_mm` | `float mm >0` | required | axial face width. |
| `pressure_deg` | `float deg` | `20` | normal pressure angle. |
| `kernel` | `mesh\|brep` | `"mesh"` | mesh or B-rep output. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `pitch_d_mm` | mm | scalar | transverse pitch diameter |
| `lead_mm` | mm | scalar | axial advance for one turn of a tooth |

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

normal module times tooth count divided by cos(beta) = 40 / cos(20 deg) mm

```json
{
  "expect": {
    "pitch_d_mm": [
      42.567110899,
      1e-06
    ]
  },
  "params": {
    "helix_deg": 20,
    "module_mm": 2,
    "teeth": 20,
    "width_mm": 10
  }
}
```

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.gear_helical --format json`
