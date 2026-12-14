# part.chamfer

Bevel edges of a B-rep by equal distances, two distances, or a distance and an angle.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `edges` | `EdgeSel` | required | the edges: names, edges(...) filters, or all. |
| `distance_mm` | `float mm >0` | required | setback on each edge's first face (its name's first operand). |
| `distance2_mm` | `float mm >0 \| None` | `null` | setback on the second face (default: distance_mm). |
| `angle_deg` | `float deg \| None` | `null` | bevel angle from the first face (instead of distance2_mm). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

Choose at most one of `distance2_mm`, `angle_deg`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume after bevelling |

## Interpretation

Roles bevel[<edge name>]. A failing distance raises E_GEOM_OP_FAILED, retry.distance_mm 0.95 x the
largest that works (distance2_mm scaled alike).

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_PARAM_TYPE`, `E_PARAM_CONFLICT`, `E_PARAM_RANGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.chamfer --json -` send just `params` on stdin.

```json
{
  "op": "part.chamfer",
  "params": {
    "distance_mm": 1,
    "edges": "box.side[+x]^box.side[+y]",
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
    "volume_mm3": 5985
  },
  "method": "exact_brep",
  "models": {
    "out": "box@v1"
  },
  "ok": true,
  "op": "part.chamfer@1.0.0",
  "summary": "volume_mm3 5985"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 5985.0 | 0.001 |

## Verification

- [`tests/ops/part/test_chamfer.py::test_d1_on_a_straight_edge_removes_the_closed_form`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_chamfer.py)
- [`tests/ops/part/test_chamfer.py::test_two_distances_and_distance_angle`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_chamfer.py)
- [`tests/ops/part/test_chamfer.py::test_bevel_names_and_too_large_distance`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_chamfer.py)
- [`tests/ops/part/test_chamfer.py::test_angle_on_60_degree_edges`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_chamfer.py)
- [`tests/ops/part/test_chamfer.py::test_retry_keeps_the_distance_ratio`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_chamfer.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.chamfer --format json`
