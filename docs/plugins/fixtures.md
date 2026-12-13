# Fixtures

Fixtures are analytic test models with exact properties: `fixture:<name>[:k=v,...]` is a valid model reference
everywhere (`fixture:box:x_mm=10`), and op examples and tests use them instead of files.

```python
import manifold3d as m3d
from cad_for_ai.plugin import MeshModel, fixture


@fixture("l_bar", kernels=("mesh",))
def l_bar(kernel: str, leg_mm: float = 20.0, t_mm: float = 2.0, h_mm: float = 10.0):
    pts = [(0, 0), (leg_mm, 0), (leg_mm, t_mm), (t_mm, t_mm), (t_mm, leg_mm), (0, leg_mm)]
    solid = m3d.Manifold.extrude(m3d.CrossSection([pts]), h_mm)
    return MeshModel.from_manifold(solid, feature="l_bar"), {"volume_mm3": (2 * leg_mm * t_mm - t_mm**2) * h_mm}
```

- The function takes `kernel` (one of `kernels`; the default is `mesh` when listed) and keyword parameters with
  defaults; it returns `(model, exact)` where `exact` holds closed-form values (`volume_mm3`, `area_mm2`, counts).
- `fixture:l_bar:kernel=brep` asks for another kernel; build123d fixtures import it inside the function.
- Name the faces (`roles_by_normal=True`, or labels and names) so examples can select `l_bar.top`.
- Exact values are polygon-exact for faceted meshes: a 64-gon prism has V = 64/2 r^2 sin(2 pi/64) h, not pi r^2 h
  (`testing.polygon(64).cylinder_mm3(r, h)`).
- In tests: `model, exact = testing.fixture_model("l_bar", leg_mm=30)`.
- A fixture name belongs to one module; registering it elsewhere raises ValueError. Fixtures are found through the
  extension index, so the module is imported only when the fixture is first used.

Built-in: `cube box cylinder sphere cone torus tube hollow_sphere two_boxes chamfer_block plate_holes prism bracket`.
