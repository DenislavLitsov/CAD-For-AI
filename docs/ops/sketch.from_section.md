# sketch.from_section

The section of a solid by a plane, as a sketch on that plane (true arcs from B-rep).

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid (B-rep or mesh); the sketch is saved as <model>-sketch. |
| `plane` | `PlaneSpec` | required | xy, yz, xz, plane:z=5 or plane(<planar face>) of the model. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | section area (exact on B-rep, polygon-exact on meshes) |
| `regions` | count | scalar | separate regions of the section |
| `holes` | count | scalar | holes inside the regions |

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_KERNEL_MISMATCH`.

## Example 1

the 10 x 20 x 30 box cut half way up

Pass this object to the MCP tool `cad_call`. For `cadforai sketch.from_section --json -` send just `params` on stdin.

```json
{
  "op": "sketch.from_section",
  "params": {
    "model": "fixture:box",
    "plane": "plane:z=15"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "rel": 1e-09
  },
  "data": {
    "area_mm2": 200,
    "holes": 0,
    "regions": 1
  },
  "method": "exact_mesh",
  "models": {
    "out": "box-sketch@v1"
  },
  "ok": true,
  "op": "sketch.from_section@1.0.0",
  "summary": "area_mm2 200, regions 1, holes 0"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 200.0 | 1e-06 |
| `regions` | 1 | 0 |

## Verification

- [`tests/ops/sketch/test_from_section.py::test_box_mesh`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_from_section.py)
- [`tests/ops/sketch/test_from_section.py::test_plate_holes`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_from_section.py)
- [`tests/ops/sketch/test_from_section.py::test_brep_arcs`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_from_section.py)

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.from_section --format json`
