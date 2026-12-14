# part.mirror

Mirror a solid about a plane; with keep_original the image is united with it.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `plane` | `PlaneSpec` | `"yz"` | the mirror plane: xy, yz, xz, plane:x=5, or plane(<planar face>). |
| `keep_original` | `bool` | `true` | unite the image with the original (false: the image alone). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the result |

## Interpretation

The image of face N is <feature>.mirror[N]; original faces keep their names, and a face merged with its
image across the plane keeps the original's name.

[Diagnostics](../errors.md) include `E_PARAM_TYPE`, `E_GEOM_OP_FAILED`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.mirror --json -` send just `params` on stdin.

```json
{
  "op": "part.mirror",
  "params": {
    "model": "fixture:box:kernel=brep",
    "plane": "plane:x=10"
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
    "volume_mm3": 12000
  },
  "method": "exact_brep",
  "models": {
    "out": "box@v1"
  },
  "ok": true,
  "op": "part.mirror@1.0.0",
  "summary": "volume_mm3 12000"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 12000.0 | 0.001 |

## Verification

- [`tests/ops/part/test_mirror.py::test_mirror_a_box_off_the_plane_doubles_the_volume`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_mirror.py)
- [`tests/ops/part/test_mirror.py::test_half_model_mirrored_onto_itself_merges`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_mirror.py)
- [`tests/ops/part/test_mirror.py::test_mirror_names_and_keep_original_false`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_mirror.py)
- [`tests/ops/part/test_mirror.py::test_a_face_given_as_plane_gets_a_retry`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_mirror.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.mirror --format json`
