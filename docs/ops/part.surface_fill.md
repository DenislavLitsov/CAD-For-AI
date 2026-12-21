# part.surface_fill

Fill a closed boundary of edges with a smooth surface patch.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `boundary` | `EdgeSel` | required | closed chain of edges (sketch entities or model edges). |
| `model` | `BrepIn \| None` | `null` | the B-rep the boundary belongs to, sewn to the patch when given. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | area of the filled surface |
| `bodies` | count | scalar | solid bodies after sewing |
| `open_edges` | count | scalar | free edges remaining on the output surface |

## Interpretation

Use sketch::all for a standalone patch. With model, select a loop of free edges.
A closed shell becomes a solid. A curved patch matches positions without a tangency guarantee.

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_GEOM_EMPTY`, `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_REF_NOT_FOUND`, `E_KERNEL_MISMATCH`.

## Example 1

a planar 10 x 10 square boundary fills with its plane: 10 x 10 = 100

Pass this object to the MCP tool `cad_call`. For `cadforai part.surface_fill --json -` send just `params` on stdin.

```json
{
  "op": "part.surface_fill",
  "params": {
    "boundary": "fixture:part_rect:w_mm=10,h_mm=10::all"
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
    "area_mm2": 100,
    "bodies": 0,
    "open_edges": 4
  },
  "method": "brep_surface_fill",
  "models": {
    "out": "surface_fill1@v1"
  },
  "ok": true,
  "op": "part.surface_fill@1.0.0",
  "summary": "area_mm2 100, bodies 0, open_edges 4"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 100.0 | 9.999999999999999e-05 |

## Verification

- [`tests/ops/part/test_direct.py::test_surface_fill`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_direct.py)
- [`tests/ops/part/test_direct.py::test_surface_fill_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_direct.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.surface_fill --format json`
