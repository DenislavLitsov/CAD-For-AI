# gcode.fill

Per-layer extruded volume against the model's sections; low layers with reasons.

**Stable** · version 1.1.0

Accepted model kinds include toolpath, mesh, brep, asm.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `toolpath` | `ToolpathIn` | required | the printed toolpath (gcode.read, slice.run or a .gcode path). |
| `model` | `MeshIn \| AsmIn` | required | the original solid or saved print.plate. |
| `min_ratio` | `float ratio` | `0.95` | least extruded / (section area x layer height) of a judged layer. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `layers_compared` | count | scalar | judged layers (no sparse infill or bridges on the plate) |
| `layers_total` | count | scalar | model layers considered, including missing layers |
| `layers_in_minimum` | count | scalar | compared layers without geometry exceptions used for min_ratio |
| `layers_excluded` | count | scalar | layers outside the comparison |
| `missing_layers` | count | scalar | expected but unprinted layers, counted as zero fill |
| `layer_reasons` | table | table | one count per exclusion or geometry exception: group reason layers |
| `min_ratio` | ratio | scalar | lowest extruded / section volume of judged layers without a reason |
| `low_layers` | table | table | judged layers under min_ratio: z_mm extruded_mm3 expected_mm3 ratio reason |

## Interpretation

Registers first. Judged: layers without sparse infill or bridges, and layers never printed (ratio 0).
Reasons: first_layer, shell, narrow (under two line widths), face (the model has one in the middle of the
layer). files.per_layer: every layer, with exclusion reasons. Verdict incomplete when no layer contributes to
the minimum. Missing layers count as zero fill.

[Diagnostics](../errors.md) include `E_TWIN_REGISTRATION`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_PARAM_RANGE`, `GCODE_LOW_FILL`, `GCODE_HIGH_FILL`.

## Example 1

A solid 20 x 20 x 2 mm box. All ten layers are compared and nine contribute to the minimum.

Pass this object to the MCP tool `cad_call`. For `cadforai gcode.fill --json -` send just `params` on stdin.

```json
{
  "op": "gcode.fill",
  "params": {
    "model": "fixture:box:x_mm=20,y_mm=20,z_mm=2",
    "toolpath": "fixture:gcode_box"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_ratio": 0.001,
    "rel": 0.0001
  },
  "checks": {
    "cols": [
      "id",
      "status",
      "value",
      "limit",
      "margin"
    ],
    "rows": [
      [
        "gcode.min_ratio",
        "pass",
        1.0131,
        0.95,
        0.0631
      ]
    ]
  },
  "data": {
    "layer_reasons": {
      "cols": [
        "group",
        "reason",
        "layers"
      ],
      "rows": [
        [
          "exception",
          "first_layer",
          1
        ]
      ]
    },
    "layers_compared": 10,
    "layers_excluded": 0,
    "layers_in_minimum": 9,
    "layers_total": 10,
    "low_layers": {
      "cols": [
        "z_mm",
        "extruded_mm3",
        "expected_mm3",
        "ratio",
        "reason"
      ],
      "rows": []
    },
    "min_ratio": 1.0131,
    "missing_layers": 0
  },
  "files": {
    "per_layer": ".cadforai/out/r-<id>-per_layer.csv"
  },
  "method": "toolpath",
  "ok": true,
  "op": "gcode.fill@1.1.0",
  "summary": "min ratio 1.013 over 9 layers without exceptions (10 compared, 10 total); 0 under 0.95",
  "verdict": "pass"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `layers_compared` | 10 | 0 |
| `layers_in_minimum` | 9 | 0 |
| `layers_excluded` | 0 | 0 |

## Verification

- [`tests/ops/gcode/test_fill.py::test_solid_box_ratio_is_the_stadium_edge_loss`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_fill.py)
- [`tests/ops/gcode/test_fill.py::test_dropped_lines_fail_and_repaired_passes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_fill.py)
- [`tests/ops/gcode/test_fill.py::test_first_layer_and_sparse_layers`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_fill.py)
- [`tests/ops/gcode/test_fill.py::test_narrow_and_shell_reasons`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_fill.py)
- [`tests/ops/gcode/test_fill.py::test_missing_layers_are_judged_empty`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_fill.py)
- [`tests/ops/gcode/test_fill.py::test_wrong_model_raises_and_over_extrusion_warns`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_fill.py)
- [`tests/ops/gcode/test_fill.py::test_summary_says_what_was_judged`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_fill.py)
- [`tests/ops/gcode/test_fill.py::test_reason_counts_do_not_double_count_bridge_and_sparse_layers`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_fill.py)

[Related operations](../capabilities.md#gcode) · [Agent guide](../agent-guide.md) · `cadforai describe gcode.fill --format json`
