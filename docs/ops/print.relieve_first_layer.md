# print.relieve_first_layer

Pull the lowest layers in (a stepped chamfer) so parts and holes do not fuse on the bed.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `MeshIn` | required | the part (a B-rep is tessellated); its lowest point is the bed. |
| `depth_mm` | `float mm >0` | `0.4` | height of the relief: the layers whose tops lie within it (at least the first). |
| `inset_mm` | `float mm >0 \| None` | `null` | inward offset of the first layer's outline (default depth_mm: a 45 deg stepped chamfer). |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | printer profile (first_layer_mm, layer_mm, line_width_mm). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `relieved_area_mm2` | mm2 | scalar | first-layer area removed (exact sections before and after) |
| `layers` | count | scalar | layers pulled in |
| `kept` | table | table | places too thin for the inset, which keep their width: x_mm y_mm width_mm area_mm2 layer (lowest kept) |
| `volume_mm3` | mm3 | scalar | volume of the relieved part |

## Interpretation

Layer i (bottom z_i) is pulled in by inset x (depth - z_i) / depth along its own exact section, corners
mitred; holes grow by the same amount. The cut faces are named <feature>.relief. A wall, rib or pin that
the inset would leave narrower than one line keeps its full width, and so its elephant foot: kept and a
warning name the place and the largest inset_mm that relieves it too. Repeat with it on the part before the
relief: insets add up. An inset that leaves no line of the first layer is E_PARAM_RANGE.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

a 20 mm cube at 0.2 mm layers: the first layer loses a 0.4 mm band, 20^2 - 19.2^2 = 31.36 mm2

Pass this object to the MCP tool `cad_call`. For `cadforai print.relieve_first_layer --json -` send just `params` on stdin.

```json
{
  "op": "print.relieve_first_layer",
  "params": {
    "model": "fixture:cube:size_mm=20"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
  },
  "data": {
    "kept": {
      "cols": [
        "x_mm",
        "y_mm",
        "width_mm",
        "area_mm2",
        "layer"
      ],
      "rows": []
    },
    "layers": 2,
    "relieved_area_mm2": 31.36,
    "volume_mm3": 7990.56
  },
  "method": "exact_mesh",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "print.relieve_first_layer@1.0.0",
  "summary": "relieved 2 layers; the first is 31.360 mm2 smaller (inset 0.4 mm)"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `relieved_area_mm2` | 31.36 | 1e-06 |
| `layers` | 2 | 0 |

## Verification

- [`tests/ops/print/test_relieve_first_layer.py::test_cube_bottom_steps`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_relieve_first_layer.py)
- [`tests/ops/print/test_relieve_first_layer.py::test_hole_grows_and_names`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_relieve_first_layer.py)
- [`tests/ops/print/test_relieve_first_layer.py::test_too_large_inset`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_relieve_first_layer.py)
- [`tests/ops/print/test_relieve_first_layer.py::test_steep_sides_lose_only_their_own_inset`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_relieve_first_layer.py)
- [`tests/ops/print/test_relieve_first_layer.py::test_a_thin_rib_keeps_its_first_layer`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_relieve_first_layer.py)
- [`tests/ops/print/test_relieve_first_layer.py::test_nothing_narrower_than_a_line_is_left`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_relieve_first_layer.py)
- [`tests/ops/print/test_relieve_first_layer.py::test_the_advice_starts_from_the_part_before_the_relief`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_relieve_first_layer.py)
- [`tests/ops/print/test_relieve_first_layer.py::test_a_part_of_thin_walls_only_is_refused`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_relieve_first_layer.py)

[Related operations](../capabilities.md#print) · [Agent guide](../agent-guide.md) · `cadforai describe print.relieve_first_layer --format json`
