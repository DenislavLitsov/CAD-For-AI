# std.hole_spec

Look up a metric screw hole or insert pocket.

**Stable** · version 1.0.0

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `size` | `str` | `"M6"` | metric size without pitch, e.g. M3. |
| `kind` | `clearance\|tap\|cbore\|csk\|heatset` | `"clearance"` | tap uses coarse pitch. Heatset assumes a CNC Kitchen standard insert. |
| `fit` | `fine\|medium\|coarse` | `"medium"` | ISO 273 shank clearance series. |
| `head` | `str` | `"auto"` | auto selects ISO4762 for cbore, ISO10642 for csk. |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `diameter_mm` | mm | scalar | drill or through diameter |
| `tap_drill_mm` | mm | scalar | cutting tap drill |
| `cbore_d_mm` | mm | scalar | counterbore diameter |
| `cbore_depth_mm` | mm | scalar | counterbore depth |
| `csk_d_mm` | mm | scalar | countersink mouth diameter |
| `csk_angle_deg` | deg | scalar | included angle |
| `heatset_d_mm` | mm | scalar | insert pocket diameter |
| `heatset_depth_mm` | mm | scalar | blind pocket depth |

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_SCHEMA_INVALID`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai std.hole_spec --json -` send just `params` on stdin.

```json
{
  "op": "std.hole_spec",
  "params": {
    "size": "M8"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 0
  },
  "data": {
    "diameter_mm": 9
  },
  "method": "analytic",
  "ok": true,
  "op": "std.hole_spec@1.0.0",
  "summary": "M8 medium clearance 9 mm"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `diameter_mm` | 9 | 0 |

## Example 2

Pass this object to the MCP tool `cad_call`. For `cadforai std.hole_spec --json -` send just `params` on stdin.

```json
{
  "op": "std.hole_spec",
  "params": {
    "kind": "tap",
    "size": "M6"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `tap_drill_mm` | 5 | 0 |

## Example 3

Pass this object to the MCP tool `cad_call`. For `cadforai std.hole_spec --json -` send just `params` on stdin.

```json
{
  "op": "std.hole_spec",
  "params": {
    "kind": "cbore"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `cbore_d_mm` | 11 | 0 |
| `cbore_depth_mm` | 6.4 | 0 |

## Example 4

Pass this object to the MCP tool `cad_call`. For `cadforai std.hole_spec --json -` send just `params` on stdin.

```json
{
  "op": "std.hole_spec",
  "params": {
    "kind": "csk"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `csk_d_mm` | 13.7 | 0 |
| `csk_angle_deg` | 90 | 0 |

## Example 5

Pass this object to the MCP tool `cad_call`. For `cadforai std.hole_spec --json -` send just `params` on stdin.

```json
{
  "op": "std.hole_spec",
  "params": {
    "kind": "heatset",
    "size": "M3"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `heatset_d_mm` | 4 | 0 |
| `heatset_depth_mm` | 6.7 | 0 |

## Verification

- [`tests/ops/std/test_hole_spec.py::test_clearance_series`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_hole_spec.py)
- [`tests/ops/std/test_hole_spec.py::test_tap_drills`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_hole_spec.py)
- [`tests/ops/std/test_hole_spec.py::test_recesses`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_hole_spec.py)
- [`tests/ops/std/test_hole_spec.py::test_heatset`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/std/test_hole_spec.py)

[Related operations](../capabilities.md#std) · [Agent guide](../agent-guide.md) · `cadforai describe std.hole_spec --format json`
