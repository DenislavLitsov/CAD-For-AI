# draw.section

A section of a solid: the cut outline (layer SECTION) and 45 deg hatching (HATCH).

**Stable** · version 1.0.0

Accepted model kinds include brep, mesh.
Output model kind is `flat`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `model` | `SolidIn` | required | the solid (B-rep: true arcs; mesh: polygons); the drawing is saved as <model>-section. |
| `plane` | `PlaneSpec` | required | xy, yz, xz, plane:z=5 or plane(<planar face>); drawn in the plane's frame. |
| `hatch_mm` | `float mm >0` | `2.0` | spacing of the hatch lines. |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `area_mm2` | mm2 | scalar | area of the drawn outline (true arcs on B-rep, polygons on meshes) |
| `regions` | count | scalar | separate regions of the section |

## Interpretation

A face lying in the plane belongs to the section: at a step the outlines of both sides are united (the whole
plate under a boss), bodies that meet count once. Curves other than arcs are chords within 0.01 mm;
accuracy.abs_mm2 states what they may miss.

[Diagnostics](../errors.md) include `E_GEOM_EMPTY`, `E_GEOM_OP_FAILED`, `E_KERNEL_MISMATCH`, `E_MODEL_INVALID`.

## Example 1

the 10 x 30 face of the box through its centre

Pass this object to the MCP tool `cad_call`. For `cadforai draw.section --json -` send just `params` on stdin.

```json
{
  "op": "draw.section",
  "params": {
    "model": "fixture:box",
    "plane": "xz"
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
    "area_mm2": 300,
    "regions": 1
  },
  "method": "exact_mesh",
  "models": {
    "out": "box-section@v1"
  },
  "ok": true,
  "op": "draw.section@1.0.0",
  "summary": "area_mm2 300, regions 1"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 300.0 | 1e-06 |
| `regions` | 1 | 0 |

## Verification

- [`tests/ops/draw/test_section.py::test_box_section`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_section.py)
- [`tests/ops/draw/test_section.py::test_hatch_spacing`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_section.py)
- [`tests/ops/draw/test_section.py::test_brep_arcs`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_section.py)
- [`tests/ops/draw/test_section.py::test_at_a_step_the_whole_outline_is_drawn`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/draw/test_section.py)

[Related operations](../capabilities.md#draw) · [Agent guide](../agent-guide.md) · `cadforai describe draw.section --format json`
