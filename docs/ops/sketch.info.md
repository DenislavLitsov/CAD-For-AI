# sketch.info

Area, loops, open ends, crossings, narrowest feature and solve state of a sketch.

**Stable** · version 1.0.0

Accepted model kinds include sketch, flat.
Read the measurements and findings in the result.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `sketch` | `SketchIn` | required | the sketch (or flat: its CUT layer). |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | area of the closed profiles (even-odd where they cross; exact) |
| `perimeter_mm` | mm | scalar | length of the profile loops |
| `loops` | count | scalar | closed loops (outer and holes) |
| `holes` | count | scalar | loops inside an odd number of others |
| `open_ends` | table | table | chain ends that do not close: at_mm, gap_mm to the next end |
| `min_feature_mm` | mm | scalar | narrowest wall or gap between facing outline parts |
| `self_intersections` | count | scalar | points where outline entities cross, touch or overlap |
| `dof` | count | scalar | degrees of freedom left (sketches) |
| `status` | enum | scalar | well \| under \| over \| inconsistent (sketches) |

## Interpretation

min_feature_mm: rays along the outline normals to the facing side (within 45 deg), arcs at 0.001 mm.

[Diagnostics](../errors.md) include `SKETCH_OPEN_END`, `SKETCH_BRANCH`, `SKETCH_SELF_INTERSECTION`.

## Example 1

60 x 40 with a d10 hole at (15, 0): 2400 - 25 pi

Pass this object to the MCP tool `cad_call`. For `cadforai sketch.info --json -` send just `params` on stdin.

```json
{
  "op": "sketch.info",
  "params": {
    "sketch": "fixture:sketch_plate"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.002
  },
  "data": {
    "area_mm2": 2321.46,
    "dof": 0,
    "holes": 1,
    "loops": 2,
    "min_feature_mm": 9.998,
    "open_ends": [],
    "perimeter_mm": 231.416,
    "self_intersections": 0,
    "status": "well"
  },
  "method": "analytic",
  "ok": true,
  "op": "sketch.info@1.0.0",
  "summary": "2 loop(s); area 2321.46 mm2; well, dof 0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 2321.46 | 0.001 |
| `loops` | 2 | 0 |
| `min_feature_mm` | 10.0 | 0.01 |

## Verification

- [`tests/ops/sketch/test_info.py::test_plate`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_info.py)
- [`tests/ops/sketch/test_info.py::test_open_ends`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_info.py)
- [`tests/ops/sketch/test_info.py::test_crossing`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_info.py)
- [`tests/ops/sketch/test_info.py::test_dof_states`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_info.py)

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.info --format json`
