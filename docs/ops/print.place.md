# print.place

Place a model on the bed: turn about z, centre its footprint, lowest point to z = 0.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part (a B-rep is tessellated). |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | printer profile whose bed_mm [x, y, height] is the build volume. |
| `rotate_deg` | `float deg` | `0` | turn about z before placing. |
| `at_mm` | `tuple[float, float] mm \| None` | `null` | plate point for the footprint centre (default: the bed centre); the bed spans 0..x, 0..y. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `fits_bed` | bool | scalar | the placed model lies on the bed and within the build height |
| `plate_transform` | factor | list | 4x4 model -> plate transform (translation column in mm) |
| `bbox_min_mm` | mm | vec3 | min corner on the plate |
| `bbox_max_mm` | mm | vec3 | max corner on the plate |

## Interpretation

The footprint centre is the centre of the turned vertices' xy bounding box (slice.run uses the same
convention). fits_bed needs the turned footprint's extents within the bed (kernel.bed.bed_fit), the placed
box inside the bed rectangle and the height within the build height. When it does not fit, <PROCESS>_BED_FIT
carries the fix: a rotate_deg that fits, or at_mm back to the bed centre.

[Diagnostics](../errors.md) include `FDM_BED_FIT`, `SLA_BED_FIT`, `SLS_BED_FIT`.

## Example 1

the generic 220 x 220 bed: turned 90 deg, the 40 mm side runs along y around the centre (110, 110)

Pass this object to the MCP tool `cad_call`. For `cadforai print.place --json -` send just `params` on stdin.

```json
{
  "op": "print.place",
  "params": {
    "model": "fixture:box:x_mm=40,y_mm=20,z_mm=10",
    "rotate_deg": 90
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
  },
  "checks": {
    "cols": [
      "id",
      "status",
      "value",
      "limit",
      "margin"
    ],
    "rows": [
      [
        "fdm.fits_bed",
        "pass",
        true,
        true,
        null
      ]
    ]
  },
  "data": {
    "bbox_max_mm": [
      120,
      130,
      10
    ],
    "bbox_min_mm": [
      100,
      90,
      0
    ],
    "fits_bed": true,
    "plate_transform": [
      [
        0,
        -1,
        0,
        110
      ],
      [
        1,
        0,
        0,
        110
      ],
      [
        0,
        0,
        1,
        0
      ],
      [
        0,
        0,
        0,
        1
      ]
    ]
  },
  "method": "exact_mesh",
  "models": {
    "out": "box@v1"
  },
  "ok": true,
  "op": "print.place@1.0.0",
  "summary": "PASS fits the 220 x 220 x 250 bed at rotate 90 deg: x 100.0..120.0, y 90.0..130.0, z 0..10.0 mm",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `bbox_min_mm[0]` | 100.0 | 1e-06 |
| `bbox_max_mm[1]` | 130.0 | 1e-06 |

## Verification

- [`tests/ops/print/test_place.py::test_bar_fits_only_turned`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_place.py)
- [`tests/ops/print/test_place.py::test_transform_centres_on_bed`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_place.py)
- [`tests/ops/print/test_place.py::test_off_bed_and_too_tall`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_place.py)

[Related operations](../capabilities.md#print) · [Agent guide](../agent-guide.md) · `cadforai describe print.place --format json`
