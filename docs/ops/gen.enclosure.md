# gen.enclosure

Box and lid around an inner space: screwed (corner posts), snapped (bead) or sliding lid.

**Stable** · version 1.3.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `asm`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `inner_mm` | `tuple[float, float, float] mm` | required | inner space x, y, z. |
| `wall_mm` | `float mm >0` | `2.0` | wall, floor and lid thickness. |
| `lid` | `screw\|snap\|slide` | `"screw"` | screw (tapped posts), snap (beads in grooves) or slide. |
| `fastener` | `str` | `"M3"` | screw size (std.hole_spec; screw only). |
| `corner_r_mm` | `float mm >=0` | `2.0` | outer vertical edge radius, at most wall_mm (0: sharp). |
| `clearance_mm` | `float mm >=0` | `0.2` | gap between lid lip (or plate) and base. |
| `lift_mm` | `float mm >0 \| None` | `null` | optional upward removal stroke for a screw lid after removing the fasteners. |
| `gap_variation_mm` | `float mm >=0 \| None` | `null` | combined one-sided variation either way on the designed gap. Enables fit checks. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `outer_mm` | mm | vec3 | outer size of the closed box |
| `volume_mm3` | mm3 | scalar | material volume of base and lid |
| `lid_gap_mm` | mm | scalar | designed gap between the lid's lip (or plate) and the base |
| `lid_engagement_mm` | mm | scalar | snap bead or slide rail engagement per side, null for screws |
| `tap_depth_mm` | mm | scalar | cylindrical depth before the drill point, null without posts |
| `fastener_pattern` | table | table | post entry in assembly coordinates, tap drill and lid clearance |
| `lid_travel_mm` | mm | scalar | slide or optional screw-lid lift stroke, null for a stationary lid |
| `lid_joint` | ref | scalar | joint for replaying the lid, null for a stationary lid |
| `withdrawal_margin_mm` | mm | scalar | distance the lip clears the rim at the end of a requested lift |
| `lid_gap_range_mm` | mm | vec2 | one-sided gap bounds after the supplied variation |
| `min_lid_gap_mm` | mm | scalar | least free space on one side after gap variation |
| `min_engagement_mm` | mm | scalar | least remaining bead or guide engagement after gap variation |
| `base_min_wall_mm` | mm | scalar | thinnest designed wall behind base features |
| `base_volume_mm3` | mm3 | scalar | material volume of the base |
| `lid_volume_mm3` | mm3 | scalar | material volume of the separate lid |

## Interpretation

models.base, models.lid (printed outer face down) and models.out (assembly; intents <feature>_clearance
and _min_wall). Outer = inner + 2 wall (slide: z + wall/2 + clearance). Steps save as <feature>_tmp_*.
Pose lid_joint from zero to lid_travel_mm. A lift must clear the rim for full withdrawal.
Gap checks require positive free space and positive remaining bead or slide engagement.
They do not model snap flexure, friction or fastener loads.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_PARAM_CONFLICT`.

## Example 1

inner 50 x 30 x 20 with 2 mm walls: outer 54 x 34 x 24, the lid snapped on

Pass this object to the MCP tool `cad_call`. For `cadforai gen.enclosure --json -` send just `params` on stdin.

```json
{
  "op": "gen.enclosure",
  "params": {
    "inner_mm": [
      50,
      30,
      20
    ],
    "lid": "snap"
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
    "base_min_wall_mm": 1.5,
    "base_volume_mm3": 10271.45,
    "lid_engagement_mm": 0.3,
    "lid_gap_mm": 0.2,
    "lid_joint": null,
    "lid_travel_mm": null,
    "lid_volume_mm3": 4904.15,
    "outer_mm": [
      54,
      34,
      24
    ],
    "tap_depth_mm": null,
    "volume_mm3": 15175.6
  },
  "method": "exact_brep",
  "models": {
    "base": "enclosure1-base@v1",
    "lid": "enclosure1-lid@v1",
    "out": "enclosure1@v1"
  },
  "more": [
    "data.fastener_pattern"
  ],
  "ok": true,
  "op": "gen.enclosure@1.3.0",
  "summary": "snap enclosure, outer 54 x 34 x 24 mm, wall 2, 15.18 cm3"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `outer_mm[0]` | 54.0 | 1e-09 |
| `outer_mm[1]` | 34.0 | 1e-09 |
| `outer_mm[2]` | 24.0 | 1e-09 |

## Example 2

Move the lid_slide joint from 0 to 52 mm to withdraw this lid through the open end.

Pass this object to the MCP tool `cad_call`. For `cadforai gen.enclosure --json -` send just `params` on stdin.

```json
{
  "op": "gen.enclosure",
  "params": {
    "inner_mm": [
      50,
      30,
      20
    ],
    "lid": "slide"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `lid_travel_mm` | 52 | 1e-08 |
| `lid_gap_mm` | 0.2 | 1e-08 |

## Example 3

After removing the screws, lift the lid by 10 mm. Its 4 mm lip clears the rim by 6 mm.

Pass this object to the MCP tool `cad_call`. For `cadforai gen.enclosure --json -` send just `params` on stdin.

```json
{
  "op": "gen.enclosure",
  "params": {
    "gap_variation_mm": 0.1,
    "inner_mm": [
      50,
      30,
      20
    ],
    "lid": "screw",
    "lift_mm": 10
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `lid_joint` | lid_lift | 0 |
| `withdrawal_margin_mm` | 6 | 1e-08 |
| `lid_gap_range_mm[0]` | 0.1 | 1e-08 |

## Example 4

The bead can lose engagement at the largest gap, so this tolerance check fails.

Pass this object to the MCP tool `cad_call`. For `cadforai gen.enclosure --json -` send just `params` on stdin.

```json
{
  "op": "gen.enclosure",
  "params": {
    "clearance_mm": 0.4,
    "gap_variation_mm": 0.15,
    "inner_mm": [
      50,
      30,
      20
    ],
    "lid": "snap"
  }
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `min_engagement_mm` | -0.05 | 1e-08 |

## Verification

- [`tests/ops/gen/test_enclosure.py::test_screw_enclosure_calls`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_enclosure.py)
- [`tests/ops/gen/test_enclosure.py::test_snap_and_slide_calls`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_enclosure.py)
- [`tests/ops/gen/test_enclosure.py::test_plans_and_errors`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_enclosure.py)
- [`tests/ops/gen/test_enclosure.py::test_intermediates_save_as_tmp`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_enclosure.py)
- [`tests/ops/gen/test_enclosure.py::test_lid_engagement_and_drill_point_limits`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_enclosure.py)
- [`tests/integration/test_generated_mechanisms.py::test_slide_withdrawal_and_pinned_replay`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_generated_mechanisms.py)
- [`tests/integration/test_generated_mechanisms.py::test_screw_pattern_aligns_with_both_reopened_parts`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_generated_mechanisms.py)
- [`tests/integration/test_generated_mechanisms.py::test_lift_unscrewed_lid_and_measure_the_actual_gap`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/integration/test_generated_mechanisms.py)
- [`tests/ops/gen/test_enclosure.py::test_variation_can_lose_contact_or_block_seating`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/gen/test_enclosure.py)

[Related operations](../capabilities.md#gen) · [Agent guide](../agent-guide.md) · `cadforai describe gen.enclosure --format json`
