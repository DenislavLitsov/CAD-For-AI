# print.split_for_bed

Cut a model too large for the bed into pieces that fit, with glue joints.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part (a B-rep is tessellated). |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | printer profile whose bed_mm the pieces must fit. |
| `joint` | `flat\|dowel` | `"flat"` | flat cut faces, or two dowel holes in each glued face (pins printed separately). |
| `dowel_mm` | `float mm >0` | `3` | pin diameter for dowel joints. |
| `clearance_mm` | `float mm >=0` | `0.15` | radial gap around a pin. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `parts` | count | scalar | pieces the model is cut into |
| `volume_mm3` | mm3 | scalar | summed volume of the parts after drilling, excluding pins |
| `input_volume_mm3` | mm3 | scalar | volume before splitting |
| `socket_volume_mm3` | mm3 | scalar | material removed for dowels |
| `cuts` | table | table | face name, axis and coordinate of each cut |
| `pieces` | table | table | part name, rotation for placement, turned size and volume |
| `bodies` | count | list | separate bodies of each part, in the order of pieces |
| `pins` | table | table | pin, neighbouring parts, axis, centre, diameter, length, socket depth and radial clearance |

## Interpretation

Tries equal-spaced XYZ grids in order of fewest planes. Up to 128 pieces and 256 grids.
Keep original coordinates. Use pieces.rotate_deg with print.place on each part.
Dowel holes reduce material. Print pin models separately. Test the clearance before assembly.
A cut can leave several loose bodies in one part (see bodies). Each gets its own two dowels. A warning
names joints with room for one dowel or none. A cut without any dowel is an error, unless it only passes
between separate solids.

[Diagnostics](../errors.md) include `E_TOO_LARGE`, `E_PROFILE_INVALID`, `E_GEOM_OP_FAILED`, `E_PARAM_RANGE`, `E_GEOM_EMPTY`.

## Example 1

volume conserved: 400 x 40 x 10; 400 mm over a 220 (or 250) mm bed -> ceil(400 / 220) = 2 pieces

Pass this object to the MCP tool `cad_call`. For `cadforai print.split_for_bed --json -` send just `params` on stdin.

```json
{
  "op": "print.split_for_bed",
  "params": {
    "model": "fixture:box:x_mm=400,y_mm=40,z_mm=10"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-07
  },
  "data": {
    "bodies": [
      1,
      1
    ],
    "cuts": {
      "cols": [
        "name",
        "axis",
        "position_mm"
      ],
      "rows": [
        [
          "split_for_bed1.cut[1]",
          "x",
          0
        ]
      ]
    },
    "input_volume_mm3": 160000,
    "parts": 2,
    "pieces": {
      "cols": [
        "model",
        "rotate_deg",
        "size_mm",
        "volume_mm3"
      ],
      "rows": [
        [
          "part1",
          0,
          [
            200,
            40,
            10
          ],
          80000
        ],
        [
          "part2",
          0,
          [
            200,
            40,
            10
          ],
          80000
        ]
      ]
    },
    "pins": {
      "cols": [
        "model",
        "part_a",
        "part_b",
        "axis",
        "center_mm",
        "diameter_mm",
        "length_mm",
        "hole_depth_mm",
        "clearance_mm"
      ],
      "rows": []
    },
    "socket_volume_mm3": 0,
    "volume_mm3": 160000
  },
  "method": "exact_mesh",
  "models": {
    "part1": "box-part1@v1",
    "part2": "box-part2@v1"
  },
  "ok": true,
  "op": "print.split_for_bed@1.0.0",
  "summary": "2 parts from 1 cut, flat joints"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `parts` | 2.0 | 0.0 |
| `volume_mm3` | 160000.0 | 0.00016 |

## Verification

- [`tests/ops/print/test_prepare.py::test_two_halves`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_prepare.py)
- [`tests/ops/print/test_prepare.py::test_dowel`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_prepare.py)
- [`tests/ops/print/test_prepare.py::test_grid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_prepare.py)
- [`tests/ops/print/test_split_dowels.py::test_every_cut_of_a_bar_gets_two_dowels`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_split_dowels.py)
- [`tests/ops/print/test_split_dowels.py::test_every_loose_leg_gets_its_own_dowels`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_split_dowels.py)
- [`tests/ops/print/test_split_dowels.py::test_two_dowels_far_apart`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_split_dowels.py)
- [`tests/ops/print/test_split_dowels.py::test_a_slanted_bar_gets_the_dowels_it_has_room_for`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_split_dowels.py)
- [`tests/ops/print/test_split_dowels.py::test_a_loose_body_without_room_is_named`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_split_dowels.py)
- [`tests/ops/print/test_split_dowels.py::test_a_cut_between_separate_solids_needs_no_dowel`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_split_dowels.py)

[Related operations](../capabilities.md#print) · [Agent guide](../agent-guide.md) · `cadforai describe print.split_for_bed --format json`
