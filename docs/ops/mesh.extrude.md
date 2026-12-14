# mesh.extrude

Extrude a closed sketch or flat profile along its plane normal into a labelled mesh.

**Stable** · version 1.0.0

Accepted model kinds include sketch, flat.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `profile` | `SketchIn` | required | a sketch's closed loops (holes by nesting) or a flat model (layer CUT, else the first closed one). |
| `height_mm` | `float mm >0` | required | length along the sketch normal. |
| `twist_deg` | `float deg` | `0` | turn of the top section (counter-clockwise about the normal). |
| `scale_top` | `tuple[float, float]` | `[1, 1]` | x, y scale of the top section ((0, 0): a cone). |
| `divisions` | `int` | `0` | extra sections; 0 = automatic (twists stay within settings.tess_tol_mm). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the extruded solid |
| `tris` | count | scalar | triangles |

## Interpretation

Roles start, end, side[<sketch edge key>] (sketch.rect: side[n] ...). Without a twist the volume is
polygon-exact.

[Diagnostics](../errors.md) include `E_TOO_LARGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.extrude --json -` send just `params` on stdin.

```json
{
  "op": "mesh.extrude",
  "params": {
    "height_mm": 10,
    "profile": "fixture:mesh_profile:x_mm=10,y_mm=10"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.01
  },
  "data": {
    "tris": 12,
    "volume_mm3": 1000
  },
  "method": "exact_mesh",
  "models": {
    "out": "extrude1@v1"
  },
  "ok": true,
  "op": "mesh.extrude@1.0.0",
  "summary": "volume_mm3 1000, tris 12"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 1000.0 | 1e-06 |

## Verification

- [`tests/ops/mesh/test_extrude.py::test_clockwise_profile_extrudes_like_counter_clockwise`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_extrude.py)
- [`tests/ops/mesh/test_extrude.py::test_roles_and_hole_volume`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_extrude.py)
- [`tests/ops/mesh/test_extrude.py::test_scaled_top_is_a_pyramid_frustum`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_extrude.py)
- [`tests/ops/mesh/test_extrude.py::test_sketch_plane_and_flat_profiles`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_extrude.py)
- [`tests/ops/mesh/test_extrude.py::test_twist_keeps_the_section`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_extrude.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.extrude --format json`
