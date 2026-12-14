# sketch.slot

A slot (two half circles joined by straight sides); edge keys s0 a0 s1 a1.

**Stable** · version 1.0.0

Creates geometry from input parameters.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `length_mm` | `float mm >0` | required | overall length, at least width_mm. |
| `width_mm` | `float mm >0` | required | width (twice the end radius). |
| `center_mm` | `tuple[float, float] mm` | `[0, 0]` | centre. |
| `angle_deg` | `float deg` | `0` | direction of the length from +x, counter-clockwise. |
| `plane` | `PlaneSpec` | `"xy"` | xy, yz, xz, plane:z=5 or <model>::plane(<face>) (origin: face centroid). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | enclosed area, exact for lines and arcs |
| `perimeter_mm` | mm | scalar | outline length |

## Interpretation

Edge keys s0 a0 s1 a1 (sides and end arcs) name extruded sides: side[s0], side[a0] ...

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai sketch.slot --json -` send just `params` on stdin.

```json
{
  "op": "sketch.slot",
  "params": {
    "length_mm": 30,
    "width_mm": 10
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-12
  },
  "data": {
    "area_mm2": 278.54,
    "perimeter_mm": 71.416
  },
  "method": "analytic",
  "models": {
    "out": "slot1@v1"
  },
  "ok": true,
  "op": "sketch.slot@1.0.0",
  "summary": "area_mm2 278.54, perimeter_mm 71.416"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 278.54 | 0.001 |

## Verification

- [`tests/ops/sketch/test_slot.py::test_slot_area`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_slot.py)
- [`tests/ops/sketch/test_slot.py::test_rotated`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_slot.py)

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.slot --format json`
