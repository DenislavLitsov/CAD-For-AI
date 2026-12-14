# check.dmls

Metal powder-bed (DMLS/SLM) check: overhangs, unsupported down-skin, thin walls.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Accepted model kinds include mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part as printed. |
| `printer` | `ProfileRef` | required | metal powder-bed printer profile (layer, overhang limit, minimum wall). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `overhang_mm2` | mm2 | scalar | projected area steeper than the printer's overhang limit |
| `unsupported_downskin_mm2` | mm2 | scalar | down-facing area without support |
| `thin_wall_min_mm` | mm | scalar | thinnest wall |

## Interpretation

Overhangs from exact layer offsets like check.fdm (a tessellated 45 deg chamfer reads 0). Reserved
contract: plugins implement it (the printer kind's process enum needs a metal entry, core issue).

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

a 45 deg chamfer under a 45 deg rule: exact layer offsets, as check.fdm, give overhang 0

```json
{
  "expect": {
    "overhang_mm2": [
      0.0,
      0.0
    ]
  },
  "params": {
    "model": "fixture:chamfer_block:angle_deg=45,segments=24",
    "printer": "printer:dmls_generic"
  }
}
```

[Related operations](../capabilities.md#check) · [Agent guide](../agent-guide.md) · `cadforai describe check.dmls --format json`
