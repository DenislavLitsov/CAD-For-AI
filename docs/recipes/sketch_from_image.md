---
op: sketch.from_image
since: "1.0.0"
stability: stable
kernels: [sketch, mesh]
tier: P0
---

# Trace a bitmap drawing into a sketch and extrude an STL

Turn a calibrated drawing into a solid and verify the opening survives an STL round trip.

## Run the example

Start at the repository root with the [development environment](../quickstart.md) active.
In Bash or PowerShell, use a fresh working folder so that files and model revisions stay together.

```sh
mkdir demo-sketch_from_image
cd demo-sketch_from_image
python ../examples/sketch_from_image/example.py
```

The [Python script](../../examples/sketch_from_image/example.py) prints one JSON object. Inspect `data`
for measurements and verdicts and `files` for deliverables.

Run a related check directly from the same directory.

```sh
cadforai sketch.from_image path=frame.png mm_per_px=0.25 simplify_mm=0
```

## Establish scale

The script builds a tiny monochrome test drawing with a white margin and a rectangular opening.
The scale is 0.25 mm per pixel, so the 160 × 80 pixel outline becomes 40 × 20 mm. The opening
is 10 × 8 mm. Confirm scale from a known physical dimension before using a scan of your own.

The `mm_per_px` input accepts a numeric value in millimetres per pixel or a string with
an explicit scale. For example, `mm_per_px="0.025 cm/px"` gives the same 40 × 20 mm outline.
You can also use `mm/px`, `um/px`, `m/px` or `in/px`. For a scan at 300 pixels per inch,
divide 25.4 by 300 and pass that number. The API schema marks this field with
`x-unit: mm_per_px`. A length alone lacks the per-pixel scale and raises `E_UNIT_DIMENSION`.

`sketch.from_image` follows the black region at a gray threshold of 0.5. The script uses
`simplify_mm=0` to retain the contour samples. Expect two loops, one hole, 720 mm² of area
and 0.125 mm trace accuracy for this input. Check loop counts before extruding.

## Check the solid

`mesh.extrude` gives the frame 3 mm of depth. `io.write` creates `frame.stl`.
After reopening it in millimeters, `measure.summary` must report a watertight mesh with one through
opening and volume near 2,160 mm³. If text or border marks become extra regions, clean the scan
or review `threshold`, `invert` and `min_area_mm2`. See [sketch tracing](../domains/sketch-and-drawings.md).
