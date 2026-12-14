# print.zones

Solid-print zones for the slicer: from solid_zone intents, tags or check.fdm sparse cores.

**Stable** · version 1.0.0

Accepted model kinds include mesh, brep.
Output model kind is `mesh`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `ModelRef` | required | the part (a B-rep is tessellated). |
| `source` | `intents\|tags\|auto` | `"intents"` | intents (solid_zone), tags (tags=) or auto (check.fdm sparse cores). |
| `tags` | `list[str]` | `[]` | tag names or face selectors (with source=tags). |
| `grow_mm` | `float mm >=0` | `0.15` | growth of each zone beyond its region. |
| `reach_mm` | `float mm >0` | `4.0` | growth all round beyond grow_mm (an intent's own wins). |
| `printer` | `ProfileRef` | `"printer:fdm_generic_0.4"` | for check.fdm and the layers (source=auto). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `zones` | table | table | per zone: name role direction_deg volume_mm3 |

## Interpretation

A zone = hull of its region per face group grown reach_mm + grow_mm all round (gcode.coverage measures
the material within reach_mm); auto zones grow the flagged neck's layers. direction_deg: infill angle.

[Diagnostics](../errors.md) include `E_PARAM_MISSING`, `E_PARAM_CONFLICT`, `E_GEOM_EMPTY`.

## Example 1

the neck (r 2.8, z 4..10) grown 2 mm into base and head: z 1.859 .. 12.141 (2 / 0.934 on the axes)

Pass this object to the MCP tool `cad_call`. For `cadforai print.zones --json -` send just `params` on stdin.

```json
{
  "op": "print.zones",
  "params": {
    "grow_mm": 0,
    "model": "fixture:neck",
    "reach_mm": 2,
    "source": "tags",
    "tags": [
      "neck.wall"
    ]
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.15
  },
  "data": {
    "zones": {
      "cols": [
        "name",
        "role",
        "direction_deg",
        "volume_mm3"
      ],
      "rows": [
        [
          "neck_wall",
          "solid",
          null,
          706.73
        ]
      ]
    }
  },
  "method": "exact_mesh",
  "models": {
    "zone_neck_wall": "neck-zone_neck_wall@v1"
  },
  "ok": true,
  "op": "print.zones@1.0.0",
  "summary": "1 zone: neck_wall 706.7 mm3"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `zones[0].volume_mm3` | 706.727 | 0.01 |

## Verification

- [`tests/ops/print/test_zones.py::test_intent_zone_on_the_neck`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_zones.py)
- [`tests/ops/print/test_zones.py::test_auto_zone_from_a_sparse_core_finding`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_zones.py)
- [`tests/ops/print/test_zones.py::test_tag_zones_and_groups`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_zones.py)
- [`tests/ops/print/test_zones.py::test_nothing_to_zone`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_zones.py)
- [`tests/ops/print/test_zones.py::test_tags_need_source_tags`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/print/test_zones.py)

[Related operations](../capabilities.md#print) · [Agent guide](../agent-guide.md) · `cadforai describe print.zones --format json`
