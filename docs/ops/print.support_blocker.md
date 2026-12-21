# print.support_blocker

A slicer modifier zone where no support may be generated.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part (a B-rep is tessellated). |
| `region` | `EntitySel` | required | faces or bodies whose bounding box the blocker covers. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `zones` | count | scalar | blocker zones made |
| `volume_mm3` | mm3 | scalar | volume of the blocker zones |

## Interpretation

Each connected region gets a box in source coordinates. A flat selection spans 1 mm across its plane.
Pass models.zone_1 and other returned references to slice.run support_blockers on the same input.

[Diagnostics](../errors.md) include `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_REF_NOT_FOUND`, `E_GEOM_EMPTY`, `E_TOO_LARGE`.

## Example 1

a blocker box around the whole 10 mm cube: one modifier zone of 10^3 = 1000 mm3

Pass this object to the MCP tool `cad_call`. For `cadforai print.support_blocker --json -` send just `params` on stdin.

```json
{
  "op": "print.support_blocker",
  "params": {
    "model": "fixture:cube",
    "region": "all"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-09
  },
  "data": {
    "volume_mm3": 1000,
    "zones": 1
  },
  "method": "exact_mesh",
  "models": {
    "zone_1": "cube-zone_1@v1"
  },
  "ok": true,
  "op": "print.support_blocker@1.0.0",
  "summary": "zones 1, volume_mm3 1000"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `zones` | 1.0 | 0.0 |
| `volume_mm3` | 1000.0 | 1.0000000000000002e-06 |

## Verification

- [`tests/ops/print/test_prepare.py::test_blockers`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_prepare.py)
- [`tests/ops/print/test_prepare.py::test_qualified_region`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_prepare.py)
- [`tests/ops/slice/test_run.py::test_support_blockers_follow_parent`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/slice/test_run.py)

[Related operations](../capabilities.md#print) · [Agent guide](../agent-guide.md) · `cadforai describe print.support_blocker --format json`
