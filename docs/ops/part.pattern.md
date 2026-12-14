# part.pattern

Cut (or add) copies of a tool body placed by a linear or polar pattern, in one boolean.

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `BrepIn` | required | the solid. |
| `tool` | `BrepIn` | required | the tool body at copy 0 (e.g. a cylinder for holes). |
| `op` | `cut\|union` | `"cut"` | cut or union. |
| `linear` | `dict \| None` | `null` | {n, step_mm, dir}: n copies step_mm apart along dir (+x or [x, y, z]). |
| `polar` | `dict \| None` | `null` | {n, angle_deg, axis, center_mm}: angle_deg apart (default 360/n). |
| `include_original` | `bool` | `true` | apply copy 0 too. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

Choose at most one of `linear`, `polar`.

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `copies` | count | scalar | copies of the tool applied |
| `volume_mm3` | mm3 | scalar | volume of the result |

## Interpretation

Roles: the tool face's role, key + copy index (cyl.wall -> <feature>.wall[2]; side[+x,2]).

[Diagnostics](../errors.md) include `E_PARAM_MISSING`, `E_PARAM_CONFLICT`, `E_PARAM_UNKNOWN`, `E_PARAM_TYPE`, `E_PARAM_RANGE`, `E_GEOM_EMPTY`, `W_PART_NO_EFFECT`, `W_PART_COINCIDENT`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai part.pattern --json -` send just `params` on stdin.

```json
{
  "op": "part.pattern",
  "params": {
    "linear": {
      "dir": "+y",
      "n": 2,
      "step_mm": 7
    },
    "model": "fixture:plate_holes:kernel=brep,n=1,d_mm=2",
    "tool": "fixture:cylinder:kernel=brep,r_mm=2.5,h_mm=5"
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
    "copies": 2,
    "volume_mm3": 1803.65
  },
  "method": "exact_brep",
  "models": {
    "out": "plate_holes@v1"
  },
  "ok": true,
  "op": "part.pattern@1.0.0",
  "summary": "copies 2, volume_mm3 1803.65"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `copies` | 2.0 | 0.0 |

## Verification

- [`tests/ops/part/test_pattern.py::test_linear_cut_of_three_holes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_pattern.py)
- [`tests/ops/part/test_pattern.py::test_polar_union_and_side_keys`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_pattern.py)
- [`tests/ops/part/test_pattern.py::test_include_original_and_bad_specs`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_pattern.py)
- [`tests/ops/part/test_pattern.py::test_dict_values_are_checked`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_pattern.py)
- [`tests/ops/part/test_pattern.py::test_coinciding_copies_and_missed_tools_warn`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/part/test_pattern.py)

[Related operations](../capabilities.md#part) · [Agent guide](../agent-guide.md) · `cadforai describe part.pattern --format json`
