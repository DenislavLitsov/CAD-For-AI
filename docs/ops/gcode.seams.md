# gcode.seams

Where the outer-wall loops start, counted per named face of the model.

**Stable** · version 1.0.0

Accepted model kinds include toolpath, mesh, brep.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `toolpath` | `ToolpathIn` | required | the printed toolpath (gcode.read, slice.run or a .gcode path). |
| `model` | `MeshIn` | required | the model it was sliced from (named faces; no_seam intents mark faces to keep clean). |
| `near_mm` | `float mm >0` | `0.8` | a seam counts on every wall face whose outline passes within this distance. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `seams` | table | table | per wall face: ref count (seams within near_mm of its outline) |
| `seams_on_tagged_faces` | count | scalar | seams on the faces of the model's no_seam intents |

## Interpretation

A seam is the start of a continuous path that prints outer wall, mapped to the wall faces of its layer's
outline. With no_seam intents the check gcode.seams_on_tagged_faces <= 0 warns.

[Diagnostics](../errors.md) include `E_TWIN_REGISTRATION`, `E_KERNEL_MISMATCH`, `E_GEOM_EMPTY`, `E_PARAM_RANGE`, `GCODE_SEAM_ON_FACE`.

## Example 1

10 layers, each outer wall starting mid-way along side +x

Pass this object to the MCP tool `cad_call`. For `cadforai gcode.seams --json -` send just `params` on stdin.

```json
{
  "op": "gcode.seams",
  "params": {
    "model": "fixture:box:x_mm=20,y_mm=20,z_mm=2",
    "toolpath": "fixture:gcode_box:seam=+x"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.005
  },
  "data": {
    "seams": {
      "cols": [
        "ref",
        "count"
      ],
      "rows": [
        [
          "box.side[+x]",
          10
        ]
      ]
    },
    "seams_on_tagged_faces": 0
  },
  "method": "toolpath",
  "ok": true,
  "op": "gcode.seams@1.0.0",
  "summary": "10 seams; most on box.side[+x] 10"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `seams[0].count` | 10 | 0 |

## Verification

- [`tests/ops/gcode/test_seams.py::test_seams_counted_on_the_start_face`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_seams.py)
- [`tests/ops/gcode/test_seams.py::test_corner_seam_counts_on_both_faces`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_seams.py)
- [`tests/ops/gcode/test_seams.py::test_no_seam_intent_warns_and_clean_face_passes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_seams.py)
- [`tests/ops/gcode/test_seams.py::test_top_and_bottom_faces_carry_no_seams`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_seams.py)
- [`tests/ops/gcode/test_seams.py::test_unknown_seams_do_not_pass`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gcode/test_seams.py)

[Related operations](../capabilities.md#gcode) · [Agent guide](../agent-guide.md) · `cadforai describe gcode.seams --format json`
