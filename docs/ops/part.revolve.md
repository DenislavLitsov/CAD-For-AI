# part.revolve

Revolve the closed profiles of a sketch about an axis into an exact solid.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `profile` | `SketchIn` | required | sketch (or flat); its loops must not cross the axis. |
| `axis` | `str` | `"z"` | x, y or z (+x ... -z, through the origin) or a sketch line; it must lie in the sketch plane. |
| `angle_deg` | `float deg` | `360` | revolution angle, (0, 360]; 360 is a full turn. |
| `model` | `BrepIn \| None` | `null` | the body for union or cut. |
| `op` | `new\|union\|cut` | `"new"` | new, union or cut with model. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the resulting solid |
| `faces` | count | scalar | B-rep faces of the result |

## Interpretation

Roles face[<sketch edge key>] for the faces each profile edge sweeps, start and end for partial turns. An
axis across the sketch plane (an XY sketch about z) is E_PARAM_RANGE: sketch on xz or yz.

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_PARAM_MISSING`, `E_PARAM_RANGE`, `W_PART_NO_EFFECT`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.revolve --json -` send just `params` on stdin.

```json
{
  "op": "part.revolve",
  "params": {
    "angle_deg": 360,
    "axis": "z",
    "profile": "fixture:part_ring_section"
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
    "faces": 4,
    "volume_mm3": 4712.39
  },
  "method": "exact_brep",
  "models": {
    "out": "revolve1@v1"
  },
  "ok": true,
  "op": "part.revolve@1.0.0",
  "summary": "volume_mm3 4712.39, faces 4"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 4712.38898 | 0.0001 |

## Verification

- [`tests/ops/part/test_revolve.py::test_full_revolution_is_pappus`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_revolve.py)
- [`tests/ops/part/test_revolve.py::test_partial_revolution_has_start_and_end`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_revolve.py)
- [`tests/ops/part/test_revolve.py::test_axis_from_a_sketch_line`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_revolve.py)
- [`tests/ops/part/test_revolve.py::test_profile_crossing_the_axis_fails`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_revolve.py)
- [`tests/ops/part/test_revolve.py::test_axis_across_the_sketch_plane_is_rejected`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_revolve.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.revolve --format json`
