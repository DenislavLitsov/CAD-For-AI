# sketch.text

Text as closed outlines (centred on the origin) [brep].

**Stable** · version 1.0.0

Requires `brep`.

Creates geometry from input parameters.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `text` | `str` | required | the characters. |
| `size_mm` | `float mm >0` | required | font size (em height) in mm. |
| `font` | `str` | `"default"` | default (build123d's single-line font, Latin-1, stroked size_mm/10 wide) or a .ttf/.otf path. |
| `plane` | `PlaneSpec` | `"xy"` | xy, yz, xz, plane:z=5 or <model>::plane(<face>) (origin: face centroid). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `width_mm` | mm | scalar | extent of the outlines along x |
| `height_mm` | mm | scalar | extent of the outlines along y |
| `area_mm2` | mm2 | scalar | area of the glyph outlines (exact B-rep faces) |
| `loops` | count | scalar | outline loops (outer and holes) |

## Interpretation

Outline edges are lines, arcs and splines (fit points at tess_tol_mm); area_mm2 is the exact face area.

[Diagnostics](../errors.md) include `E_PARAM_RANGE`, `E_GEOM_EMPTY`, `E_DEP_MISSING`, `E_MODEL_LOAD`.

## Example 1

Pass this object to the MCP tool `cad_call`. For `cadforai sketch.text --json -` send just `params` on stdin.

```json
{
  "op": "sketch.text",
  "params": {
    "size_mm": 10,
    "text": "I"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.01
  },
  "data": {
    "area_mm2": 7.585,
    "height_mm": 7.8,
    "loops": 1,
    "width_mm": 1
  },
  "method": "exact_brep",
  "models": {
    "out": "text1@v1"
  },
  "ok": true,
  "op": "sketch.text@1.0.0",
  "summary": "width_mm 1, height_mm 7.8, area_mm2 7.585"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `area_mm2` | 7.5854 | 0.001 |

## Verification

- [`tests/ops/sketch/test_text.py::test_letter_i`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_text.py)
- [`tests/ops/sketch/test_text.py::test_loops`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_text.py)

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.text --format json`
