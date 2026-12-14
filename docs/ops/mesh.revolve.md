# mesh.revolve

Revolve a closed sketch or flat profile about its v axis into a labelled mesh.

**Stable** · version 1.0.0

Accepted model kinds include sketch, flat.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `profile` | `SketchIn` | required | a sketch or flat model; its local u is the radius and v the axis (a sketch on plane xz turns about the model z axis, as rotate-extrude does); the profile must stay on one side of the axis. |
| `angle_deg` | `float deg` | `360` | turn angle in (-360, 360], 360 = a closed ring; negative turns clockwise about v. |
| `segments` | `int \| None` | `null` | segments of a full turn; default from settings.tess_tol_mm on the largest radius. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the revolved solid |
| `tris` | count | scalar | triangles |

## Interpretation

Roles: face[<sketch edge key>] for the surface each profile entity sweeps; start and end caps for a
partial turn. Polygon-exact volume: n sin(2 pi/n) Int_P r dA (Pappus on the inscribed n-gon).

[Diagnostics](../errors.md) include `E_TOO_LARGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai mesh.revolve --json -` send just `params` on stdin.

```json
{
  "op": "mesh.revolve",
  "params": {
    "profile": "fixture:mesh_profile:x_mm=10,y_mm=5,u0_mm=10,plane=xz",
    "segments": 100
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.019868792685368
  },
  "data": {
    "tris": 800,
    "volume_mm3": 4709.29
  },
  "method": "exact_mesh",
  "models": {
    "out": "revolve1@v1"
  },
  "ok": true,
  "op": "mesh.revolve@1.0.0",
  "summary": "volume_mm3 4709.29, tris 800"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 4709.288964698503 | 1e-06 |

## Verification

- [`tests/ops/mesh/test_revolve.py::test_pappus_ring_is_polygon_exact`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_revolve.py)
- [`tests/ops/mesh/test_revolve.py::test_partial_turn_has_caps`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_revolve.py)
- [`tests/ops/mesh/test_revolve.py::test_profile_on_the_negative_side_and_axis_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_revolve.py)
- [`tests/ops/mesh/test_revolve.py::test_profile_touching_the_axis_closes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/mesh/test_revolve.py)

[Related operations](../capabilities.md#mesh) · [Agent guide](../agent-guide.md) · `cadforai describe mesh.revolve --format json`
