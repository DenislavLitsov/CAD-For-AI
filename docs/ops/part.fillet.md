# part.fillet

Round edges of a B-rep with a constant radius.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `edges` | `EdgeSel` | required | the edges: names ("plate.side[e]^plate.side[n]"), edges(...) filters, or all. |
| `radius_mm` | `float mm >0` | required | blend radius. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume after rounding |
| `edges_filleted` | count | scalar | edges rounded (seams and free edges are skipped) |
| `max_radius_mm` | mm | scalar | largest radius that works on these edges (within 0.01 mm) |

## Interpretation

Roles blend[<edge name>] (corner patches where three edges meet: blend[<vertex name>]); other faces keep
their names. A radius that fails raises E_GEOM_OP_FAILED naming the edge, with retry.radius_mm = 0.95 x
the largest radius that works; max_radius_mm reports that limit on success.

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_PARAM_TYPE`, `E_REF_NOT_FOUND`, `E_KERNEL_MISMATCH`, `W_PART_EDGES_SKIPPED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.fillet --json -` send just `params` on stdin.

```json
{
  "op": "part.fillet",
  "params": {
    "edges": "all",
    "model": "fixture:box:kernel=brep",
    "radius_mm": 1
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.01,
    "rel": 1e-06
  },
  "data": {
    "edges_filleted": 12,
    "max_radius_mm": 4.992,
    "volume_mm3": 5949.83
  },
  "method": "exact_brep",
  "models": {
    "out": "box@v1"
  },
  "ok": true,
  "op": "part.fillet@1.0.0",
  "summary": "volume_mm3 5949.83, edges_filleted 12, max_radius_mm 4.992"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 5949.834793 | 0.001 |

## Verification

- [`tests/ops/part/test_fillet.py::test_r1_on_all_edges_of_a_box`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_fillet.py)
- [`tests/ops/part/test_fillet.py::test_r2_on_one_straight_edge_removes_the_closed_form`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_fillet.py)
- [`tests/ops/part/test_fillet.py::test_blend_names_follow_the_edge_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_fillet.py)
- [`tests/ops/part/test_fillet.py::test_too_large_radius_gives_a_retry_below_the_max`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_fillet.py)
- [`tests/ops/part/test_fillet.py::test_names_survive_a_parameter_change`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_fillet.py)
- [`tests/ops/part/test_fillet.py::test_seam_edges_are_skipped_or_rejected`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_fillet.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.fillet --format json`
