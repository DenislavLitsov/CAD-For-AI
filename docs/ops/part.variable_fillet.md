# part.variable_fillet

Round an edge with a radius that varies along it.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `edge` | `EdgeSel` | required | the edge (or chain of tangent edges) to round. |
| `radii_mm` | `list[float] mm` | required | radii spaced evenly from the edge's start to its end (two values: a linear ramp). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the result |

## Interpretation

One seed follows its full tangent contour in kernel order. Use 2 to 256 positive radii.
Additional stations interpolate smoothly. On a closed loop the first and last radii must match.

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_GEOM_EMPTY`, `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_REF_NOT_FOUND`, `E_KERNEL_MISMATCH`.

## Example 1

radii [2, 2] on the 30 mm edge of the 10 x 20 x 30 box removes r^2 (1 - pi/4) L = 25.752, as part.fillet

Pass this object to the MCP tool `cad_call`. For `cadforai part.variable_fillet --json -` send just `params` on stdin.

```json
{
  "op": "part.variable_fillet",
  "params": {
    "edge": "box.side[+x]^box.side[+y]",
    "model": "fixture:box:kernel=brep",
    "radii_mm": [
      2,
      2
    ]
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
    "volume_mm3": 5974.25
  },
  "method": "exact_brep",
  "models": {
    "out": "box@v1"
  },
  "ok": true,
  "op": "part.variable_fillet@1.0.0",
  "summary": "volume_mm3 5974.25"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 5974.247779607694 | 0.005974247779607694 |

## Verification

- [`tests/ops/part/test_direct.py::test_variable_fillet`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_direct.py)
- [`tests/ops/part/test_direct.py::test_variable_fillet_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_direct.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.variable_fillet --format json`
