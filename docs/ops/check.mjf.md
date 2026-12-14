# check.mjf

Multi Jet Fusion print check: trapped powder, the thinnest wall and escape holes.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part as printed. |
| `printer` | `ProfileRef` | required | powder-bed fusion printer profile (min_wall_mm, min_escape_hole_mm). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `trapped_powder_volume_mm3` | mm3 | scalar | powder sealed in voids without an escape hole |
| `min_wall_mm` | mm | scalar | thinnest wall |
| `escape_holes` | count | scalar | holes into cavities of at least the printer's minimum |

## Interpretation

Like check.sls with the fusing agent's limits. Reserved contract: plugins implement it.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

hollow sphere 10/8 without escape holes traps its cavity, 4/3 pi 8^3 = 2144.661 mm3

```json
{
  "expect": {
    "escape_holes": [
      0,
      0.0
    ],
    "trapped_powder_volume_mm3": [
      2144.661,
      0.02
    ]
  },
  "params": {
    "model": "fixture:hollow_sphere",
    "printer": "printer:sls_generic_pa12"
  }
}
```

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.mjf --format json`
