# arch.stair

A straight stair flight with equal risers no higher than a maximum.

**Reserved interface. A provider is required before this operation can run.** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `total_rise_mm` | `float mm >0` | required | floor-to-floor height. |
| `max_riser_mm` | `float mm >0` | required | largest allowed riser. |
| `tread_mm` | `float mm >0` | required | tread depth (going). |
| `width_mm` | `float mm >0` | required | stair width. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `risers` | count | scalar | number of risers |
| `riser_mm` | mm | scalar | height of each riser |
| `run_mm` | mm | scalar | horizontal length of the flight |

## Interpretation

Produces a B-rep solid. Reserved contract.

## Acceptance cases

Each case gives input parameters and expected values with relative tolerances. A zero target uses an absolute tolerance.

ceil(2800 / 180) = 16 risers of 2800 / 16 = 175 mm

```json
{
  "expect": {
    "riser_mm": [
      175.0,
      1e-09
    ],
    "risers": [
      16,
      0.0
    ]
  },
  "params": {
    "max_riser_mm": 180,
    "total_rise_mm": 2800,
    "tread_mm": 280,
    "width_mm": 1000
  }
}
```

[Related operations](../capabilities.md#arch) · [Agent guide](../agent-guide.md) · `cadforai describe arch.stair --format json`
