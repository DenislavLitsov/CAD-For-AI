# part.split

Split a solid by a plane; above is the side the plane's normal points to.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `plane` | `PlaneSpec` | required | the cutting plane: xy, yz, xz, plane:z=5, or plane(<planar face>). |
| `keep` | `both\|above\|below` | `"both"` | both (models above and below), above or below (model out). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volumes_mm3` | mm3 | map | volume of each kept side: above, below |

## Interpretation

The new faces are <feature>.cut; other faces keep their names on both sides. A tag whose faces are on one
side only stays there.

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_PARAM_TYPE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.split --json -` send just `params` on stdin.

```json
{
  "op": "part.split",
  "params": {
    "model": "fixture:box:kernel=brep",
    "plane": "plane:z=10"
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
    "volumes_mm3": {
      "above": 4000,
      "below": 2000
    }
  },
  "method": "exact_brep",
  "models": {
    "above": "box-above@v1",
    "below": "box-below@v1"
  },
  "ok": true,
  "op": "part.split@1.0.0",
  "summary": "above 4000 mm3, below 2000 mm3"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volumes_mm3.above` | 4000.0 | 0.001 |
| `volumes_mm3.below` | 2000.0 | 0.001 |

## Verification

- [`tests/ops/part/test_split.py::test_split_a_box_at_mid_height`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_split.py)
- [`tests/ops/part/test_split.py::test_keep_one_side_and_tilted_plane`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_split.py)
- [`tests/ops/part/test_split.py::test_plane_missing_the_model_fails`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_split.py)
- [`tests/ops/part/test_split.py::test_a_model_far_from_the_origin_is_split_where_it_lies`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_split.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.split --format json`
