# sketch.from_image

Trace the dark shapes of a raster image into closed outlines (polylines).

**Stable** · version 1.1.0

Creates geometry from input parameters.
Output model kind is `sketch`.

## Inputs

| Parameter | Type and units | Default | Meaning |
| --- | --- | --- | --- |
| `path` | `FileIn` | required | image file (PNG, JPEG, BMP, TIFF; alpha over white). |
| `mm_per_px` | `float mm_per_px >0` | required | size of one pixel in mm. A number or a scale such as "0.025 cm/px". |
| `threshold` | `float >0 <1` | `0.5` | grey level (0 black .. 1 white) separating ink from paper. |
| `invert` | `bool` | `false` | trace light shapes instead of dark ones. |
| `simplify_mm` | `float mm >=0` | `0.1` | simplification tolerance (0 keeps every traced vertex). |
| `min_area_mm2` | `float mm2 >=0` | `1.0` | loops smaller than this are dropped. |
| `plane` | `PlaneSpec` | `"xy"` | xy, yz, xz, plane:z=5 or <model>::plane(<face>). |
| `feature` | string | automatic | feature id of the produced entities (default: <op short><n>) |
| `save_as` | string | automatic | workspace name for the produced model |

## Results

| Metric | Unit | Shape | Meaning |
| --- | --- | --- | --- |
| `loops` | count | scalar | traced loops kept (outer and holes) |
| `holes` | count | scalar | loops inside an odd number of others |
| `area_mm2` | mm2 | scalar | area of the traced region (even-odd) |
| `width_mm` | mm | scalar | extent of the loops along x |
| `height_mm` | mm | scalar | extent of the loops along y |

## Interpretation

Marching squares at the threshold: straight edges lie halfway between pixel centres, square corners lose
0.125 px2. The image's bottom-left corner is at (0, 0), +y up.

[Diagnostics](../errors.md) include `E_MODEL_LOAD`, `E_GEOM_EMPTY`.

## Example 1

manual: a centred black rectangle of 200 by 100 pixels on a 220 by 120 white drawing.png

Use a 220 by 120 pixel white drawing.png with a black 200 by 100 pixel rectangle centered in it.

Pass this object to the MCP tool `cad_call`. For `cadforai sketch.from_image --json -` send just `params` on stdin.

```json
{
  "op": "sketch.from_image",
  "params": {
    "mm_per_px": 0.5,
    "path": "drawing.png"
  }
}
```

Recorded result at normal detail. Local IDs, metadata and machine-specific values are omitted or replaced.

```json
{
  "accuracy": {
    "abs_mm": 0.25
  },
  "data": {
    "area_mm2": 4999.875,
    "height_mm": 50,
    "holes": 0,
    "loops": 1,
    "width_mm": 100
  },
  "method": "sampled",
  "models": {
    "out": "from_image1@v1"
  },
  "ok": true,
  "op": "sketch.from_image@1.1.0",
  "summary": "1 loop(s), 0 hole(s), area 4999.88 mm2, 100 x 50 mm"
}
```

| Expected metric | Value | Absolute tolerance |
| --- | --- | --- |
| `width_mm` | 100 | 1e-06 |
| `height_mm` | 50 | 1e-06 |
| `loops` | 1 | 0 |
| `holes` | 0 | 0 |
| `area_mm2` | 5000 | 0.25 |

## Verification

- [`tests/ops/sketch/test_from_image.py::test_black_rect`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_from_image.py)
- [`tests/ops/sketch/test_from_image.py::test_pixel_calibration_units`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_from_image.py)
- [`tests/ops/sketch/test_from_image.py::test_invert_frame`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_from_image.py)
- [`tests/ops/sketch/test_from_image.py::test_min_area`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_from_image.py)
- [`tests/ops/sketch/test_from_image.py::test_envelope_is_json`](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/tests/ops/sketch/test_from_image.py)

[Related operations](../capabilities.md#sketch) · [Agent guide](../agent-guide.md) · `cadforai describe sketch.from_image --format json`
