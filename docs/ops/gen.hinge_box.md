# gen.hinge_box

A print-in-place box whose lid turns on a print.pip_hinge.

**Stable** · version 1.0.1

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
| `outer_mm` | mm | vec3 | closed tray size excluding the hinge |
| `range_max_deg` | deg | scalar | how far the lid opens |
| `joint` | str | scalar | name of the lid joint in models.assembly |
| `pin_gap_mm` | mm | scalar | minimum clearance intent including facet loss |
| `rim_gap_mm` | mm | scalar | closed separation of tray rims |
| `print_size_mm` | mm | vec3 | printed size including the hinge |
| `closed_size_mm` | mm | vec3 | closed envelope including hardware |
| `volume_mm3` | mm3 | scalar | volume of both connected halves |

## Interpretation

Print models.out flat at 180 degrees. Open models.assembly to move lid_open from 0 to 180.
outer_mm describes the closed trays. closed_size_mm includes the hinge. Verify clearances with a gauge.
A resolved component warning means a single tray cannot check the full hinge. Verify the print
using check.intent on models.out with the sliced toolpath.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_GEOM_OP_FAILED`, `E_PROFILE_INVALID`.

## Example 1

outer = inner + 2 wall; the hinge's clearance intent is print.pip_hinge's guaranteed gap: the printer's fit.pip_radial_mm less the pins' facet loss and 0.002 mm

Pass this object to the MCP tool `cad_call`. For `cadforai gen.hinge_box --json -` send just `params` on stdin.

```json
{
  "op": "gen.hinge_box",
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

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
  },
  "data": {
    "closed_size_mm": [
      54,
      42.401,
      24
    ],
    "joint": "lid_open",
    "outer_mm": [
      54,
      34,
      24
    ],
    "pin_gap_mm": 0.3462,
    "print_size_mm": [
      54,
      77.201,
      15.801
    ],
    "range_max_deg": 180,
    "rim_gap_mm": 0.45,
    "volume_mm3": 20440.37
  },
  "method": "exact_mesh",
  "models": {
    "assembly": "hinge_box1-assembly@v1",
    "base": "hinge_box1-base@v1",
    "lid": "hinge_box1-lid@v1",
    "out": "hinge_box1@v1"
  },
  "ok": true,
  "op": "gen.hinge_box@1.0.1",
  "summary": "outer_mm (54, 34, 24), range_max_deg 180, joint lid_open",
  "warn": [
    {
      "code": "W_INTENT_LOST",
      "msg": "gen.hinge_box: intent hinge_box1_hinge_clearance removed (target hinge_box1_hinge.pocket gone); intent hinge_box1_hinge_z_gap_layers removed (target hinge_box1_hinge.pocket gone) (resolved: individual trays omit checks for the other tray. Use models.out for print checks and models.assembly for motion)"
    },
    {
      "code": "W_INTENT_LOST",
      "msg": "gen.hinge_box: intent hinge_box1_hinge_clearance removed (target hinge_box1_hinge.pin gone); intent hinge_box1_hinge_z_gap_layers removed (target hinge_box1_hinge.pin gone); intent hinge_box1_hinge_solid_zone removed (target hinge_box1_hinge.pin gone) (resolved: individual trays omit checks for the other tray. Use models.out for print checks and models.assembly for motion)"
    }
  ]
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `outer_mm[0]` | 54.0 | 5.4e-08 |
| `outer_mm[1]` | 34.0 | 3.4e-08 |
| `outer_mm[2]` | 24.0 | 2.4000000000000003e-08 |

## Verification

- [`tests/ops/gen/test_accessories.py::test_hinge_box`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_accessories.py)
- [`tests/ops/gen/test_accessories.py::test_hinge_fit`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_accessories.py)
- [`tests/ops/gen/test_accessories.py::test_missing_hinge_target_is_an_error`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_accessories.py)
- [`tests/integration/test_generated_accessories.py::test_assembly_reopens`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_generated_accessories.py)

[Related operations](../capabilities.md#gen) · [Agent guide](../agent-guide.md) · `cadforai describe gen.hinge_box --format json`
