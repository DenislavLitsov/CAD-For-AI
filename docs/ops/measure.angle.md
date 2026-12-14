# measure.angle

Angle between faces, edges, axes, planes and directions (exact normals, never raw facets).

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `a` | `EntitySel` | required | one face, edge, axis(...) or plane (`<model>::<selector>`; `asm::part/...` for assembly parts). |
| `b` | `Dir3 \| EntitySel` | required | another entity like a, or a direction (+x -x +y -y +z -z or [x,y,z]). |
| `pose` | `dict[str, float \| str]` | `{}` | assembly joint values for part-qualified refs; home pose when empty. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `angle_deg` | deg | scalar | angle between the two directions |
| `supplement_deg` | deg | scalar | 180 - angle_deg (two planar faces at an edge: their interior angle) |
| `fit_rms_mm` | mm | scalar | meshes: rms of the primitive fits the directions came from |

## Interpretation

Planar faces count by their outward normal, directions as given (0..180); lines, axes and circles have no
sign (0..90). A cylinder or cone face has one angle only against its axis direction (a 45 deg chamfer cone
reads 45 against the face under it). Meshes use plane, cylinder and cone fits (fit_rms_mm).

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai measure.angle --json -` send just `params` on stdin.

```json
{
  "op": "measure.angle",
  "params": {
    "a": "fixture:chamfer_block::chamfer_block.chamfer",
    "b": "fixture:chamfer_block::chamfer_block.bottom"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_deg": 1e-09,
    "abs_mm": 1e-09
  },
  "data": {
    "angle_deg": 45,
    "fit_rms_mm": 0,
    "supplement_deg": 135
  },
  "method": "exact_mesh",
  "ok": true,
  "op": "measure.angle@1.0.0",
  "summary": "angle 45 deg (chamfer_block.chamfer to chamfer_block.bottom)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `angle_deg` | 45.0 | 1e-06 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai measure.angle --json -` send just `params` on stdin.

```json
{
  "op": "measure.angle",
  "params": {
    "a": "fixture:cube::cube.side[+x]",
    "b": "+z"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `angle_deg` | 90.0 | 1e-06 |

## Verification

- [`tests/ops/measure/test_angle.py::test_box_chamfer_brep`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_angle.py)
- [`tests/ops/measure/test_angle.py::test_chamfer_cone_both_kernels`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_angle.py)
- [`tests/ops/measure/test_angle.py::test_conventions`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_angle.py)
- [`tests/ops/measure/test_angle.py::test_varying_angle_is_an_error`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_angle.py)
- [`tests/ops/measure/test_angle.py::test_curved_face_error_retries_its_axis`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/measure/test_angle.py)

[Related operations](../capabilities.md#measure) · [Agent guide](../agent-guide.md) · `cadforai describe measure.angle --format json`
