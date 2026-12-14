# gcode.bridges

Stretches of bead laid over nothing (bridges and cantilevers), per layer.

**Stable** · version 1.0.0

Accepted model kinds include toolpath, mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `toolpath` | `ToolpathIn` | required | the printed toolpath (gcode.read, slice.run or a .gcode path). |
| `model` | `MeshIn \| None` | `null` | the model it was sliced from: findings then name the nearest face. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `unsupported_beads` | count | scalar | stretches of bead over nothing, 1 mm or longer |
| `max_unsupported_mm` | mm | scalar | longest such stretch |

## Interpretation

A bead point is carried when a bead of the layer below overlaps it by a quarter of its width; sparse
infill, ironing and support are not tested. Anchored stretches (bridges) are info, free ones warn.

[Diagnostics](../errors.md) include `E_TWIN_REGISTRATION`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_PARAM_RANGE`, `GCODE_UNSUPPORTED`.

## Example 1

a solid box: every bead lies on the layer below

Pass this object to the MCP tool `cad_call`. For `cadforai gcode.bridges --json -` send just `params` on stdin.

```json
{
  "op": "gcode.bridges",
  "params": {
    "toolpath": "fixture:gcode_box:z_mm=0.6"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.1
  },
  "data": {
    "max_unsupported_mm": 0,
    "unsupported_beads": 0
  },
  "method": "toolpath",
  "ok": true,
  "op": "gcode.bridges@1.0.0",
  "summary": "no bead over air for 1 mm or more"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `unsupported_beads` | 0 | 0 |

## Verification

- [`tests/ops/gcode/test_bridges.py::test_bridge_span_is_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_bridges.py)
- [`tests/ops/gcode/test_bridges.py::test_cantilever_is_free_and_supported_layer_is_clean`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_bridges.py)
- [`tests/ops/gcode/test_bridges.py::test_model_gives_face_refs`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_bridges.py)
- [`tests/ops/gcode/test_bridges.py::test_layer_below_by_print_height`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_bridges.py)

[Related operations](../capabilities.md#gcode) · [Agent guide](../agent-guide.md) · `cadforai describe gcode.bridges --format json`
