# model.transform

Move, rotate, scale or mirror a model of any kind; names, tags and intents are kept.

**Stable** · version 1.0.0

Accepted model kinds include mesh, surface, pointcloud, brep, sketch, flat, asm, toolpath.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | any model. |
| `translate_mm` | `tuple[float, float, float] mm` | `[0, 0, 0]` | move (last). |
| `rotate_deg` | `tuple[float, float, float] deg` | `[0, 0, 0]` | extrinsic x, y, z turns. |
| `axis` | `Dir3 \| None` | `null` | extra turn axis (after rotate_deg). |
| `angle_deg` | `float deg` | `0` | turn about axis. |
| `about_mm` | `tuple[float, float, float] mm` | `[0, 0, 0]` | centre of turns, scale, mirror. |
| `scale` | `float` | `1.0` | uniform factor. |
| `mirror` | `x\|y\|z \| None` | `null` | negate x, y or z (first). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `bbox_min_mm` | mm | vec3 | min corner of the moved model |
| `bbox_max_mm` | mm | vec3 | max corner of the moved model |

## Interpretation

Tags and intents stay on their faces; their directions and points move too. Pieces of a face (top~1) keep
their numbers. Assemblies move rigidly; drawings and toolpaths stay in xy.
cam.post refuses shifted paths: set the origin on the machine.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai model.transform --json -` send just `params` on stdin.

```json
{
  "op": "model.transform",
  "params": {
    "model": "fixture:cube",
    "rotate_deg": [
      0,
      0,
      90
    ],
    "translate_mm": [
      5,
      0,
      0
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1.7320508075688775e-08,
    "rel": 1e-09
  },
  "data": {
    "bbox_max_mm": [
      10,
      5,
      10
    ],
    "bbox_min_mm": [
      0,
      -5,
      0
    ]
  },
  "method": "exact_mesh",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "model.transform@1.0.0",
  "summary": "bbox_min_mm (0, -5, 0), bbox_max_mm (10, 5, 10)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `bbox_min_mm[0]` | 0.0 | 1e-09 |
| `bbox_max_mm[0]` | 10.0 | 1e-09 |

## Verification

- [`tests/ops/model/test_transform.py::test_translate_rotate_scale_mirror_mesh`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_transform.py)
- [`tests/ops/model/test_transform.py::test_rotation_order_and_axis_angle`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_transform.py)
- [`tests/ops/model/test_transform.py::test_every_kind`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_transform.py)
- [`tests/ops/model/test_transform.py::test_brep_keeps_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_transform.py)
- [`tests/ops/model/test_transform.py::test_a_part_from_a_moved_fitted_outline_is_the_moved_part`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_transform.py)
- [`tests/ops/model/test_transform_constraints.py::test_the_constraints_fit_the_moved_drawing`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/model/test_transform_constraints.py)
- [`tests/ops/cam/test_nc.py::test_the_posted_file_of_a_moved_path_is_the_moved_file`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/cam/test_nc.py)

[Related operations](../capabilities.md#model) · [Agent guide](../agent-guide.md) · `cadforai describe model.transform --format json`
