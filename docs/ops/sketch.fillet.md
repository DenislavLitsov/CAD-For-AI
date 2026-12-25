# sketch.fillet

Round the corners of closed profiles with tangent arcs of one radius.

**Stable** · version 1.0.0

Accepted model kinds include sketch, flat.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `sketch` | `SketchIn` | required | the sketch (or flat: its CUT layer). |
| `radius_mm` | `float mm >0` | required | fillet radius. |
| `vertices` | `list[str] \| str` | `"all"` | all, or corners as named points: e0.p1 (the end of entity e0), a list or "e0.p1,e2.p0". |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model (default: the next version of sketch) |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | area after filleting |
| `filleted` | count | scalar | corners rounded |

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_GEOM_EMPTY`, `E_REF_NOT_FOUND`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai sketch.fillet --json -` send just `params` on stdin.

```json
{
  "op": "sketch.fillet",
  "params": {
    "radius_mm": 2,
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
    "area_mm2": 796.566,
    "filleted": 4
  },
  "method": "analytic",
  "models": {
    "out": "sketch_rect@v1"
  },
  "ok": true,
  "op": "sketch.fillet@1.0.0",
  "summary": "area_mm2 796.566, filleted 4"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 796.566 | 0.001 |
| `filleted` | 4 | 0 |

## Verification

- [`tests/ops/sketch/test_fillet.py::test_all_corners`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_fillet.py)
- [`tests/ops/sketch/test_fillet.py::test_one_vertex`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_fillet.py)
- [`tests/ops/sketch/test_fillet.py::test_too_big`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_fillet.py)

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.fillet --format json`
