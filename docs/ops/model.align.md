# model.align

Turn a model so that one face lies on the bed (or on xy, yz or xz), facing outward.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep, surface.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | a mesh, brep or surface. |
| `face` | `OneFace` | required | the face to put down (one face; planar, or a nearly flat mesh label). |
| `to` | `bed\|xy\|yz\|xz` | `"bed"` | bed or xy (face on z = 0 facing -z), yz (on x = 0 facing -x) or xz (on y = 0 facing -y). |
| `center` | `bool` | `true` | centre the model's bounding box on 0 along the two other axes. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `rotation_deg` | deg | vec3 | extrinsic x, y, z rotation applied (model.transform rotate_deg) |
| `translation_mm` | mm | vec3 | translation applied after the rotation |
| `bbox_min_mm` | mm | vec3 | min corner of the aligned model |
| `bbox_max_mm` | mm | vec3 | max corner of the aligned model |

## Interpretation

The smallest rotation turns the face's outward normal onto the target direction; rotation_deg and
translation_mm reproduce the move with model.transform (rotate_deg, then translate_mm). to=bed lifts the
model when part of it would lie below z = 0 (W_ALIGN_LIFTED); to=xy never lifts.

[Diagnostics](../errors.md) include `W_ALIGN_LIFTED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai model.align --json -` send just `params` on stdin.

```json
{
  "op": "model.align",
  "params": {
    "face": "box.side[+x]",
    "model": "fixture:box"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_deg": 1e-09,
    "abs_mm": 3.741657386773942e-08
  },
  "data": {
    "bbox_max_mm": [
      15,
      10,
      10
    ],
    "bbox_min_mm": [
      -15,
      -10,
      0
    ],
    "rotation_deg": [
      0,
      90,
      0
    ],
    "translation_mm": [
      -15,
      0,
      5
    ]
  },
  "method": "exact_mesh",
  "models": {
    "out": "box@v1"
  },
  "ok": true,
  "op": "model.align@1.0.0",
  "summary": "bbox_min_mm (-15, -10, 0), bbox_max_mm (15, 10, 10), rotation_deg (0, 90, 0)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `rotation_deg[1]` | 90.0 | 1e-09 |
| `bbox_min_mm[2]` | 0.0 | 1e-09 |
| `bbox_max_mm[2]` | 10.0 | 1e-09 |

## Verification

- [`tests/ops/model/test_align.py::test_side_face_goes_to_the_bed`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_align.py)
- [`tests/ops/model/test_align.py::test_coordinate_planes_and_center`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_align.py)
- [`tests/ops/model/test_align.py::test_lifted_when_the_face_is_not_lowest`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_align.py)

[Related operations](../capabilities.md#model) · [Agent guide](../agent-guide.md) · `cadforai describe model.align --format json`
