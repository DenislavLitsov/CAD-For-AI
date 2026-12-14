# Choose units and interpret accuracy

Begin with [measure.summary](../ops/measure.summary.md). Check `kind`, `units`, `size_mm`,
`bodies` and the validity fields that apply to the model. Compare a dimension with something
the person knows, such as a 10 mm bore or a 100 mm plate. An apparently reasonable file can
be consistently wrong by a scale factor.

## Read the field names

| Field | What the number describes |
| --- | --- |
| `size_mm` | Three lengths along the coordinate axes |
| `area_mm2` | Surface area in square millimetres |
| `volume_mm3` | Enclosed volume in cubic millimetres |
| `density_g_cm3` | Mass per cubic centimetre of solid material |
| `mass_g` | Mass in grams |
| `hole_dev_um` | Pair of deviations in micrometres |
| `angle_deg` | Angle in degrees |

The description of each operation gives the units of its numeric inputs. A plain number
uses the declared unit. Parameters accepting converted lengths can also take a string such as
`"0.25 in"`. Quote the full `"key=value with spaces"` argument in the shell.
An STL may carry no usable length unit. When the source is known to be millimetres,
use `cadforai io.read path=part.stl units=mm save_as=part`. Keep `W_UNITS_ASSUMED`
visible to the person until the scale is established.

Scaling a length by 25.4 scales area by 645.16 and volume by 16,387.064.
At a fixed density, the mass estimate changes by the same factor as volume.
Correct the interpretation at import and rerun downstream operations.

## Distinguish exact geometry, facets and estimates

- **B-rep.** Analytic surfaces and curves can preserve a true circle. Exact-kernel
  results still have numerical tolerances. Inspect `accuracy` and the operation notes.
- **Mesh.** Polygon-exact volume describes the triangles provided. A cylinder
  approximated with flat sides encloses less volume than its circumscribed analytic
  cylinder. A radius fitted through its vertices can still recover the original radius.
- **Tessellation.** `W_AUTO_TESSELLATED` indicates a conversion. Record the source revision
  and tolerance. Reduce the chord tolerance or use a direct B-rep operation when a small
  difference controls the decision.
- **Sampling and voxels.** A minimum from a sample set may miss an isolated feature.
  Repeat with finer settings or inspect a cross section at the reported position.
  Keep resolution and sampling settings with the result.

The geometry's manufacturing tolerance, measurement accuracy and process variation
are different quantities. A near-threshold result needs another check if a plausible
change within the stated uncertainty would reverse the decision.

## Example with two scales in one result

```sh
cadforai fit.iso286 nominal_mm=10 hole=H7 shaft=g6
```

For this fit the operation returns hole deviations of 0 to 15 µm and shaft deviations
of −14 to −5 µm. The smallest permitted diametral gap is 10.000 − 9.995 = 0.005 mm.
The largest is 10.015 − 9.986 = 0.029 mm. Divide by two for the nominal radial gap
of concentric cylinders. Surface condition, shape errors, temperature and assembly
misalignment require separate evidence.

Use [fit.iso286](../ops/fit.iso286.md) for size limits,
[fit.check](../ops/fit.check.md) for two measured faces, and
[fit.stackup](../ops/fit.stackup.md) for a chain of dimensions.
The [fits guide](../domains/fits-and-cutting.md) explains the supported classes and assumptions.
