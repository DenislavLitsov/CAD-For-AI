# draw.gdt

Add face-referenced geometric tolerance frames to a drawing.

**Stable** · version 0.1.0

Requires `brep`.

Accepted model kinds include flat, sketch, brep.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `target` | `FlatIn` | required | the drawing of the model. |
| `model` | `BrepIn` | required | the B-rep the frames refer to. |
| `frames` | `list[dict]` | required | [{kind (flatness, position, ...), value_mm, ref (face name), datums}]. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the next version of target) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `frames` | table | table | frames placed, one row each: kind value_mm ref |

## Interpretation

Use flatness, parallelism or position. Reference one face per control and one named planar datum for parallelism.
These are named annotations. Evaluate the as-modeled geometry with measure.gdt.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_GEOM_EMPTY`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_MODEL_INVALID`, `E_KERNEL_MISMATCH`, `E_TOO_LARGE`, `E_REF_NOT_FOUND`, `E_REF_AMBIGUOUS`.

## Example 1

one flatness frame of 0.05 mm on the bracket's plate.end is placed once and echoes its value

Pass this object to the MCP tool `cad_call`. For `cadforai draw.gdt --json -` send just `params` on stdin.

```json
{
  "op": "draw.gdt",
  "params": {
    "frames": [
      {
        "kind": "flatness",
        "ref": "plate.end",
        "value_mm": 0.05
      }
    ],
    "model": "fixture:bracket",
    "target": "fixture:sketch_plate"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "frames": [
      {
        "datum": null,
        "kind": "flatness",
        "ref": "plate.end",
        "value_mm": 0.05
      }
    ]
  },
  "method": "analytic",
  "models": {
    "out": "sketch_plate-gdt@v1"
  },
  "ok": true,
  "op": "draw.gdt@0.1.0",
  "summary": "1 named geometric tolerance frames"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `frames[0].value_mm` | 0.05 | 5.000000000000001e-11 |
| `frames[0].kind` | flatness | 0 |

## Verification

- [`tests/ops/draw/test_sheets.py::test_frames`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_sheets.py)
- [`tests/ops/draw/test_sheets.py::test_invalid_frames`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_sheets.py)

[Related operations](../capabilities.md#draw) · [Agent guide](../agent-guide.md) · `cadforai describe draw.gdt --format json`
