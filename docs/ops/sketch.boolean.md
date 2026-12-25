# sketch.boolean

Union, difference (a minus b) or intersection of two sketches' profiles on one plane.

**Stable** · version 1.0.0

Accepted model kinds include sketch, flat.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `a` | `SketchIn` | required | first sketch (its plane is the result's). |
| `b` | `SketchIn` | required | second sketch, on the same plane (any in-plane frame). |
| `op` | `union\|cut\|intersect` | required | union, cut or intersect. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the next version of a; for op=intersect the name of a with -boolean added) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | area of the result |
| `regions` | count | scalar | separate regions of the result |

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`.

## Example 1

a r5 circle centred on the right edge adds half its area: 800 + 25 pi / 2

Pass this object to the MCP tool `cad_call`. For `cadforai sketch.boolean --json -` send just `params` on stdin.

```json
{
  "op": "sketch.boolean",
  "params": {
    "a": "fixture:sketch_rect",
    "b": "fixture:sketch_circle:x_mm=20",
    "op": "union"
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
    "area_mm2": 839.27,
    "regions": 1
  },
  "method": "analytic",
  "models": {
    "out": "sketch_rect@v1"
  },
  "ok": true,
  "op": "sketch.boolean@1.0.0",
  "summary": "area_mm2 839.27, regions 1"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 839.27 | 0.001 |
| `regions` | 1 | 0 |

## Verification

- [`tests/ops/sketch/test_boolean.py::test_rect_and_circle`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_boolean.py)
- [`tests/ops/sketch/test_boolean.py::test_lens`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_boolean.py)
- [`tests/ops/sketch/test_boolean.py::test_other_plane`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_boolean.py)

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.boolean --format json`
