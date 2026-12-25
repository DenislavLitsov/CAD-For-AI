# sketch.offset

Grow (distance_mm > 0) or shrink (< 0) the closed profiles of a sketch, keeping true arcs.

**Stable** · version 1.0.0

Accepted model kinds include sketch, flat.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `sketch` | `SketchIn` | required | the sketch (or flat: its CUT layer). |
| `distance_mm` | `float mm` | required | offset distance; > 0 grows the material, < 0 shrinks it (holes move the other way). |
| `join` | `round\|miter\|square` | `"round"` | corner joins where the outline opens: round (arc), miter (sharp; cut at 5 d if longer), square (cut at d). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the next version of sketch) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | area after the offset |
| `area_change_mm2` | mm2 | scalar | area after minus area before |

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `W_SKETCH_POLYLINE`.

## Example 1

40 x 20 grown by 2, round corners: (40 + 4)(20 + 4) - 4 (4 - pi)

Pass this object to the MCP tool `cad_call`. For `cadforai sketch.offset --json -` send just `params` on stdin.

```json
{
  "op": "sketch.offset",
  "params": {
    "distance_mm": 2,
    "sketch": "fixture:sketch_rect"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-09
  },
  "data": {
    "area_change_mm2": 252.566,
    "area_mm2": 1052.566
  },
  "method": "analytic",
  "models": {
    "out": "sketch_rect@v1"
  },
  "ok": true,
  "op": "sketch.offset@1.0.0",
  "summary": "area_mm2 1052.566, area_change_mm2 252.566"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 1052.566 | 0.001 |
| `area_change_mm2` | 252.566 | 0.001 |

## Verification

- [`tests/ops/sketch/test_offset.py::test_rect_round`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_offset.py)
- [`tests/ops/sketch/test_offset.py::test_joins`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_offset.py)
- [`tests/ops/sketch/test_offset.py::test_inward_and_holes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_offset.py)

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.offset --format json`
