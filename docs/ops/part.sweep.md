# part.sweep

Sweep the closed profiles of a sketch along a path into an exact solid.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `profile` | `SketchIn` | required | sketch (or flat) at the path's start, across the path. |
| `path` | `EntitySel` | required | sketch entities ("rail::e0+e1", "rail::all") or B-rep edges, joined. |
| `frenet` | `bool` | `false` | Frenet frame (helices); false: corrected Frenet. |
| `model` | `BrepIn \| None` | `null` | the body for union or cut. |
| `op` | `new\|union\|cut` | `"new"` | new, union or cut with model. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the resulting solid |

## Interpretation

Roles start, end, side[<sketch edge key>]. The profile is swept as placed: one far from the path's start
warns W_PART_PROFILE_OFF_PATH.

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_PARAM_MISSING`, `E_PARAM_TYPE`, `E_REF_NOT_FOUND`, `W_PART_NO_EFFECT`, `W_PART_PROFILE_OFF_PATH`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.sweep --json -` send just `params` on stdin.

```json
{
  "op": "part.sweep",
  "params": {
    "path": "fixture:box:kernel=brep::box.side[-x]^box.side[-y]",
    "profile": "fixture:part_circle:r_mm=1,cx_mm=-5,cy_mm=-10"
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
    "volume_mm3": 94.25
  },
  "method": "exact_brep",
  "models": {
    "out": "sweep1@v1"
  },
  "ok": true,
  "op": "part.sweep@1.0.0",
  "summary": "volume_mm3 94.25"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 94.24778 | 0.001 |

## Verification

- [`tests/ops/part/test_sweep.py::test_straight_sweep_is_a_prism`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_sweep.py)
- [`tests/ops/part/test_sweep.py::test_quarter_bend_is_pappus`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_sweep.py)
- [`tests/ops/part/test_sweep.py::test_sweep_along_model_edges`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_sweep.py)
- [`tests/ops/part/test_sweep.py::test_open_path_gap_fails`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_sweep.py)
- [`tests/ops/part/test_sweep.py::test_holed_profile_keeps_start_and_end`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_sweep.py)
- [`tests/ops/part/test_sweep.py::test_profile_far_from_the_path_warns`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_sweep.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.sweep --format json`
