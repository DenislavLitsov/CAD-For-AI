# part.hole

Drill holes into a planar face at face-frame positions, by diameter or by screw size.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `face` | `OneFace` | required | a planar face. |
| `at_mm` | `list[tuple[float, float] mm \| tuple[float, float, float] mm]` | required | [x, y] in the face frame, or [x, y, z]. |
| `diameter_mm` | `float mm >0 \| None` | `null` | drill diameter. |
| `spec` | `str \| None` | `null` | screw size (M6): std.hole_spec. |
| `kind` | `simple\|cbore\|csk\|tapped` | `"simple"` | tapped drills the tap drill. |
| `fit` | `fine\|medium\|coarse` | `"medium"` | spec clearance (ISO 273). |
| `depth_mm` | `float mm >0 \| None` | `null` | none: through. |
| `cbore_d_mm` | `float mm >0 \| None` | `null` | kind=cbore. |
| `cbore_depth_mm` | `float mm >0 \| None` | `null` | kind=cbore. |
| `csk_d_mm` | `float mm >0 \| None` | `null` | kind=csk. |
| `csk_angle_deg` | `float deg` | `90` | included angle. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

Choose at most one of `diameter_mm`, `spec`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `holes` | count | scalar | holes drilled |
| `diameter_mm` | mm | scalar | drill diameter (tap drill for tapped holes) |
| `volume_removed_mm3` | mm3 | scalar | material removed |

## Interpretation

Frame: global X, Y on faces parallel to XY, else y up the slope. Roles wall[i] floor[i] tip[i]
cbore_wall[i] cbore_floor[i] csk[i]. Warns when a hole breaks out of the face.

[Diagnostics](../errors.md) include `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_PARAM_MISSING`, `E_PARAM_CONFLICT`, `E_GEOM_OP_FAILED`, `E_GEOM_EMPTY`, `W_PART_HOLE_BREAKOUT`, `W_PART_COINCIDENT`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.hole --json -` send just `params` on stdin.

```json
{
  "op": "part.hole",
  "params": {
    "at_mm": [
      [
        0,
        0
      ]
    ],
    "depth_mm": 10,
    "diameter_mm": 5,
    "face": "box.side[+x]",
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
    "diameter_mm": 5,
    "holes": 1,
    "volume_removed_mm3": 196.35
  },
  "method": "exact_brep",
  "models": {
    "out": "box@v1"
  },
  "ok": true,
  "op": "part.hole@1.0.0",
  "summary": "holes 1, diameter_mm 5, volume_removed_mm3 196.35"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_removed_mm3` | 196.349541 | 0.001 |

## Verification

- [`tests/ops/part/test_hole.py::test_blind_flat_hole_removes_the_cylinder`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_hole.py)
- [`tests/ops/part/test_hole.py::test_face_frame_on_a_side_face`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_hole.py)
- [`tests/ops/part/test_hole.py::test_through_hole_names_and_a_second_hole`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_hole.py)
- [`tests/ops/part/test_hole.py::test_spec_takes_the_diameter_from_std_hole_spec`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_hole.py)
- [`tests/ops/part/test_hole.py::test_counterbore_countersink_and_tapped_volumes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_hole.py)
- [`tests/ops/part/test_hole.py::test_curved_face_and_outside_position_are_rejected`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_hole.py)
- [`tests/ops/part/test_hole.py::test_unused_sizes_breakouts_and_repeats`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_hole.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.hole --format json`
