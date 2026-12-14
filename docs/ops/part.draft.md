# part.draft

Tilt faces by a draft angle about a neutral plane so the part releases along pull.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `faces` | `FaceSel` | required | planar, cylindrical or conical faces to draft (usually the walls along pull). |
| `angle_deg` | `float deg` | required | draft angle; positive opens the faces toward pull (the part narrows along pull). |
| `pull` | `Dir3` | `"+z"` | the mould's pull direction. |
| `neutral` | `PlaneSpec \| None` | `null` | the plane whose section is kept (default: normal to pull through the lowest point along pull). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume after drafting |

## Interpretation

Drafted faces keep their names. measure.draft on the result reads angle_deg on the drafted faces.

[Diagnostics](../errors.md) include `E_GEOM_OP_FAILED`, `E_PARAM_TYPE`, `E_PARAM_RANGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.draft --json -` send just `params` on stdin.

```json
{
  "op": "part.draft",
  "params": {
    "angle_deg": 1,
    "faces": "faces(parallel=z)",
    "model": "fixture:cube:kernel=brep"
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
    "volume_mm3": 965.5
  },
  "method": "exact_brep",
  "models": {
    "out": "cube@v1"
  },
  "ok": true,
  "op": "part.draft@1.0.0",
  "summary": "volume_mm3 965.5"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 965.4961 | 0.001 |

## Verification

- [`tests/ops/part/test_draft.py::test_one_degree_on_the_sides_of_a_cube_is_a_frustum`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_draft.py)
- [`tests/ops/part/test_draft.py::test_drafted_faces_keep_names_and_tilt_toward_pull`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_draft.py)
- [`tests/ops/part/test_draft.py::test_neutral_plane_at_the_top_grows_the_base`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_draft.py)
- [`tests/ops/part/test_draft.py::test_a_face_along_pull_cannot_be_drafted_by_90`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_draft.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.draft --format json`
