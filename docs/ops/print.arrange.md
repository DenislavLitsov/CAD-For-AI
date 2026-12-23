# print.arrange

Pack models onto build plates (shelf packing, largest first); one assembly per plate.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `asm`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `models` | `list[MeshIn]` | required | the parts (B-reps are tessellated); each appears once. |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | printer profile whose bed_mm is the plate. |
| `gap_mm` | `float mm >=0` | `5.0` | least distance between parts (half of it to the bed's edges). |
| `rotate` | `bool` | `true` | also try each part turned 90 deg, and at another angle when the bed takes it only that way. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `plates` | count | scalar | build plates used |
| `placed` | table | table | per model, in input order: model plate x_mm y_mm rotation_deg |
| `utilisation_ratio` | ratio | scalar | footprint area of all parts / (plates x bed area) |

## Interpretation

Each part is turned so its smallest bounding rectangle that fits is axis-aligned; rectangles fill
rows (shelves) gap_mm apart and gap_mm / 2 inside the bed's edges; a new plate opens when one is full; each
layout is centred on the bed. x_mm, y_mm: centre of the turned footprint, rotation_deg: turn about z
(slice.run's convention). models.plate<k>: assembly of plate k's parts (lowest points on z = 0), intents and
tags lifted part-qualified (part/target). Parts are named after their models; a repeated name counts up to
a free one (leg, leg_2, ...).

[Diagnostics](../errors.md) include `E_PARAM_RANGE`.

## Example 1

two 50 mm cubes 5 mm apart, the pair centred on the generic 220 x 220 bed

Pass this object to the MCP tool `cad_call`. For `cadforai print.arrange --json -` send just `params` on stdin.

```json
{
  "op": "print.arrange",
  "params": {
    "gap_mm": 5,
    "models": [
      "fixture:cube:size_mm=50",
      "fixture:cube:size_mm=50"
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 1e-06
  },
  "data": {
    "placed": {
      "cols": [
        "model",
        "plate",
        "x_mm",
        "y_mm",
        "rotation_deg"
      ],
      "rows": [
        [
          "cube",
          1,
          82.5,
          110,
          0
        ],
        [
          "cube_2",
          1,
          137.5,
          110,
          0
        ]
      ]
    },
    "plates": 1,
    "utilisation_ratio": 0.1033
  },
  "method": "exact_mesh",
  "models": {
    "plate1": "arrange1-plate1@v1"
  },
  "ok": true,
  "op": "print.arrange@1.0.0",
  "summary": "2 models on 1 plate, utilisation 0.1033"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `plates` | 1 | 0 |
| `placed[0].x_mm` | 82.5 | 1e-06 |
| `placed[1].x_mm` | 137.5 | 1e-06 |

## Verification

- [`tests/ops/print/test_arrange.py::test_four_blocks_one_plate`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_arrange.py)
- [`tests/ops/print/test_arrange.py::test_second_plate_and_turns`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_arrange.py)
- [`tests/ops/print/test_arrange.py::test_plate_assemblies_and_intents`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_arrange.py)
- [`tests/ops/print/test_arrange.py::test_too_large_part`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_arrange.py)
- [`tests/ops/print/test_arrange.py::test_parts_keep_half_a_gap_from_the_bed_edges`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_arrange.py)
- [`tests/ops/print/test_arrange.py::test_every_model_is_on_a_plate`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_arrange.py)
- [`tests/ops/print/test_arrange.py::test_part_that_fits_as_given_is_placed`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_arrange.py)
- [`tests/ops/print/test_arrange.py::test_part_that_fits_only_at_an_angle_is_turned`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_arrange.py)

[Related operations](../capabilities.md#print) · [Agent guide](../agent-guide.md) · `cadforai describe print.arrange --format json`
