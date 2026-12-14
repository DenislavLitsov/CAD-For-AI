# part.extrude

Extrude a sketch's closed profiles along its normal into an exact solid.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `profile` | `SketchIn` | required | sketch (or flat: its CUT layer); crossing loops fill even-odd. |
| `distance_mm` | `float mm` | required | along the sketch normal (negative: the other way). |
| `both` | `bool` | `false` | distance_mm to each side. |
| `taper_deg` | `float deg` | `0` | positive narrows away from the profile. |
| `until` | `OneFace \| None` | `null` | a planar face of model to run up to. |
| `model` | `BrepIn \| None` | `null` | the body for union, cut or until. |
| `op` | `new\|union\|cut` | `"new"` | new, union or cut with model. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the resulting solid |
| `faces` | count | scalar | B-rep faces of the result |

## Interpretation

Roles start, end, side[<sketch edge key>] (sketch.rect: side[n|e|s|w]); model faces keep their names.

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_PARAM_MISSING`, `E_PARAM_CONFLICT`, `E_NOT_IMPLEMENTED`, `W_PART_NO_EFFECT`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.extrude --json -` send just `params` on stdin.

```json
{
  "op": "part.extrude",
  "params": {
    "distance_mm": 8,
    "profile": "fixture:part_rect:w_mm=60,h_mm=40"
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
    "faces": 6,
    "volume_mm3": 19200
  },
  "method": "exact_brep",
  "models": {
    "out": "extrude1@v1"
  },
  "ok": true,
  "op": "part.extrude@1.0.0",
  "summary": "volume_mm3 19200, faces 6"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 19200.0 | 0.0001 |

## Verification

- [`tests/ops/part/test_extrude.py::test_plate_volume_area_and_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_extrude.py)
- [`tests/ops/part/test_extrude.py::test_bracket_recipe_volume_counts_and_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_extrude.py)
- [`tests/ops/part/test_extrude.py::test_both_and_negative_distance`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_extrude.py)
- [`tests/ops/part/test_extrude.py::test_taper_volume_is_a_frustum`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_extrude.py)
- [`tests/ops/part/test_extrude.py::test_union_and_cut_into_a_model`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_extrude.py)
- [`tests/ops/part/test_extrude.py::test_until_a_planar_face`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_extrude.py)
- [`tests/ops/part/test_extrude.py::test_a_pocket_splitting_the_end_face_numbers_its_pieces`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_extrude.py)
- [`tests/ops/part/test_extrude.py::test_until_on_a_model_far_from_the_origin`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_extrude.py)
- [`tests/ops/part/test_extrude.py::test_until_a_tilted_face_with_a_circle`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_extrude.py)
- [`tests/ops/part/test_extrude.py::test_crossing_loops_fill_even_odd`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_extrude.py)
- [`tests/ops/part/test_extrude.py::test_a_cut_that_misses_warns`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_extrude.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.extrude --format json`
