# viewer.views

List saved camera views and assembly poses, or read a verified view by ID.

**Stable** · version 1.1.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `view_id` | `str \| None` | `null` | ID from the views table for full camera, pose and display settings. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `count` | count | scalar | matching verified views |
| `ignored` | count | scalar | unverified records excluded |
| `views` | table | table | view_id label model available pose orthographic |
| `view` | factor | map | requested view including camera and display settings |

## Interpretation

Use viewer.focus with view_id to offer the view to the human. The label is user data.
Use physical joint positions for calculations. Hidden parts and explosion are display aids.
Optional appearance records CAD, studio or zebra display settings and ambient shading.
Surface lighting cannot establish dimensional or curvature accuracy.

[Diagnostics](../errors.md) include `E_REF_STALE`, `E_REF_NOT_FOUND`, `E_PARAM_TYPE`, `E_SCHEMA_INVALID`, `E_PATH_OUTSIDE`.

## Example 1

A fresh project has no saved views.

Pass this object to the MCP tool `cad_call`. For `cadforai viewer.views --json -` send just `params` on stdin.

```json
{
  "op": "viewer.views",
  "params": {}
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "data": {
    "count": 0,
    "ignored": 0,
    "view": {},
    "views": {
      "cols": [
        "view_id",
        "label",
        "model",
        "available",
        "pose",
        "orthographic"
      ],
      "rows": []
    }
  },
  "ok": true,
  "op": "viewer.views@1.1.0",
  "summary": "0 saved views, 0 unverified records excluded"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `count` | 0 | 0 |

## Verification

- [`tests/ops/viewer/test_views.py::test_saved_pose_and_callout`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/viewer/test_views.py)
- [`tests/ops/viewer/test_views.py::test_appearance_round_trip_and_tampering`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/viewer/test_views.py)
- [`tests/ops/viewer/test_views.py::test_unverified_views`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/viewer/test_views.py)

[Related operations](../capabilities.md#viewer) · [Agent guide](../agent-guide.md) · `cadforai describe viewer.views --format json`
