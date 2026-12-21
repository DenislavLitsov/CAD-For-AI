# gen.bracket

L, T or corner bracket with screw holes and an inner fillet (exact B-rep).

**Stable** · version 1.2.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `brep`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `kind` | `L\|T\|corner` | `"L"` | L (two legs), T (a flange with a web) or corner (L with a gusset). |
| `thickness_mm` | `float mm >0` | `3` | plate thickness. |
| `leg_a_mm` | `float mm >0` | `30` | leg (or flange) length along x. |
| `leg_b_mm` | `float mm >0` | `40` | leg (or web) height along z. |
| `width_mm` | `float mm >0` | `20` | width along y. |
| `holes` | `str \| None` | `"M4"` | screw size for clearance holes. Use null or none for an undrilled bracket. |
| `fillet_mm` | `float mm >=0` | `2` | radius of the inner corner fillets (0: none). |
| `hole_fit` | `fine\|medium\|coarse` | `"medium"` | clearance series passed to std.hole_spec and part.hole. |
| `seat_d_mm` | `float mm >0 \| None` | `null` | optional outside diameter of the required head or washer footprint on each drilled face. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `volume_mm3` | mm3 | scalar | volume of the bracket |
| `holes` | count | scalar | holes drilled |
| `hole_d_mm` | mm | scalar | clearance diameter, null when undrilled |
| `seat_limit_mm` | mm | scalar | largest seating diameter allowing 1 mm to adjacent edges on every leg |
| `edge_margin_mm` | mm | scalar | smallest material margin around the hole or specified seat |
| `hole_locations` | table | table | face reference and hole centre on the selected face |

## Interpretation

Profile in x-z extruded along y; sides <feature>.side[<key>] (L: bottom end_a inner_a inner_b end_b back).
Allow 1 mm between the hole or seating disk and nearby edges, including the fillet and gusset.
The seat is a clearance check. No recess is cut and tool access is separate. Steps save as <feature>_tmp_*.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

3 x 20 x (30 + 40 - 3) = 4020 mm3

Pass this object to the MCP tool `cad_call`. For `cadforai gen.bracket --json -` send just `params` on stdin.

```json
{
  "op": "gen.bracket",
  "params": {
    "fillet_mm": 0,
    "holes": null,
    "kind": "L",
    "leg_a_mm": 30,
    "leg_b_mm": 40,
    "thickness_mm": 3,
    "width_mm": 20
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
    "edge_margin_mm": null,
    "hole_d_mm": null,
    "hole_locations": {
      "cols": [
        "ref",
        "at_mm"
      ],
      "rows": []
    },
    "holes": 0,
    "seat_limit_mm": null,
    "volume_mm3": 4020
  },
  "method": "exact_brep",
  "models": {
    "out": "bracket1@v1"
  },
  "ok": true,
  "op": "gen.bracket@1.2.0",
  "summary": "L bracket t3 legs 30/40 w20: 4020.0 mm3, 0 holes"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `volume_mm3` | 4020.0 | 0.001 |
| `holes` | 0 | 0 |

## Example 2

Check the seating footprint beside the central gusset before drilling.

Pass this object to the MCP tool `cad_call`. For `cadforai gen.bracket --json -` send just `params` on stdin.

```json
{
  "op": "gen.bracket",
  "params": {
    "holes": "M4",
    "kind": "corner",
    "seat_d_mm": 8,
    "width_mm": 28
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `seat_limit_mm` | 9 | 1e-08 |
| `edge_margin_mm` | 1.5 | 1e-08 |
| `holes` | 4 | 0 |

## Verification

- [`tests/integration/test_generated_mechanisms.py::test_reopened_bracket_bores_intersect_planned_hole_centres`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_generated_mechanisms.py)
- [`tests/ops/gen/test_bracket.py::test_l_bracket_calls_and_volume`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_bracket.py)
- [`tests/ops/gen/test_bracket.py::test_t_and_corner_plans`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_bracket.py)
- [`tests/ops/gen/test_bracket.py::test_holes_must_fit`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_bracket.py)
- [`tests/ops/gen/test_bracket.py::test_bad_sizes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_bracket.py)
- [`tests/ops/gen/test_bracket.py::test_t_fillet_is_limited_by_the_flange`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_bracket.py)
- [`tests/ops/gen/test_bracket.py::test_seat_margin_and_gusset_retry`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_bracket.py)

[Related operations](../capabilities.md#gen) · [Agent guide](../agent-guide.md) · `cadforai describe gen.bracket --format json`
