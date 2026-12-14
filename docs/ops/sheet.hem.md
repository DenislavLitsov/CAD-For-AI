# sheet.hem

Hem free straight edges of a sheet part: flat, open, teardrop or rolled.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | a sheet part. |
| `edge` | `EdgeSel` | required | free straight edges. |
| `kind` | `flat\|open\|teardrop\|rolled` | `"flat"` | flat, open, teardrop or rolled (a curl). |
| `width_mm` | `float mm >0 \| None` | `null` | outside width (flat, open, teardrop). |
| `opening_mm` | `float mm >=0 \| None` | `null` | leg gap (open; teardrop optional). |
| `radius_mm` | `float mm >0 \| None` | `null` | curl radius (teardrop, rolled). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `bends` | count | scalar | bends the hem added |
| `volume_mm3` | mm3 | scalar | metal volume after the hem |

## Interpretation

Roles hem[<edge name>]. A flat hem folds about a 0.001 mm radius. A parameter the kind does not use:
E_PARAM_CONFLICT.

[Diagnostics](../errors.md) include `E_KERNEL_MISMATCH`, `E_PARAM_TYPE`, `E_PARAM_MISSING`, `E_PARAM_RANGE`, `E_PARAM_CONFLICT`, `E_GEOM_OP_FAILED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai sheet.hem --json -` send just `params` on stdin.

```json
{
  "op": "sheet.hem",
  "params": {
    "edge": "fl.edge[tip]",
    "kind": "open",
    "model": "fixture:part_sheet_l",
    "opening_mm": 2,
    "width_mm": 8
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
    "bends": 1,
    "volume_mm3": 1159.91
  },
  "method": "exact_brep",
  "models": {
    "out": "part_sheet_l@v1"
  },
  "ok": true,
  "op": "sheet.hem@1.0.0",
  "summary": "bends 1, volume_mm3 1159.91"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `bends` | 1.0 | 0.0 |

## Verification

- [`tests/ops/sheet/test_hem.py::test_open_hem_adds_its_leg`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_hem.py)
- [`tests/ops/sheet/test_hem.py::test_hem_names_and_kinds`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_hem.py)
- [`tests/ops/sheet/test_hem.py::test_missing_width_and_plain_solid`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_hem.py)
- [`tests/ops/sheet/test_hem.py::test_unused_parameters_and_narrow_hems`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sheet/test_hem.py)

[Related operations](../capabilities.md#sheet) · [Agent guide](../agent-guide.md) · `cadforai describe sheet.hem --format json`
