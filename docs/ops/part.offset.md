# part.offset

Grow (positive) or shrink (negative) a solid by a constant distance normal to its faces.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `distance_mm` | `float mm` | required | offset distance; positive grows (edges and corners become round), negative shrinks. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume after the offset |

## Interpretation

Faces keep their names; growing adds the round joins blend[<edge name>] and blend[<vertex name>]. A box
grown by r has V + A r + pi (a + b + c) r^2 + 4/3 pi r^3 (Steiner).

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_PARAM_RANGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.offset --json -` send just `params` on stdin.

```json
{
  "op": "part.offset",
  "params": {
    "distance_mm": -1,
    "model": "fixture:box:kernel=brep"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-06
  },
  "data": {
    "volume_mm3": 4032
  },
  "method": "exact_brep",
  "models": {
    "out": "box@v1"
  },
  "ok": true,
  "op": "part.offset@1.0.0",
  "summary": "volume_mm3 4032"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 4032.0 | 0.001 |

## Verification

- [`tests/ops/part/test_offset.py::test_grow_a_box_follows_steiner`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_offset.py)
- [`tests/ops/part/test_offset.py::test_shrink_a_box_keeps_sharp_edges`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_offset.py)
- [`tests/ops/part/test_offset.py::test_offset_names_and_collapse`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_offset.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.offset --format json`
