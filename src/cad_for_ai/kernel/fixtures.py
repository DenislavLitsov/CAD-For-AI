"""Analytic test models (section 4.15): "fixture:<name>[:k=v,...]" is accepted anywhere a model is.

The key `kernel` selects the kernel; the default is mesh when the fixture supports it (results, methods and golden
files are then the same on every Python) and brep for B-rep-only fixtures such as bracket. Mesh fixtures with
`segments` report polygon-exact values; without it the count follows tess_tol_mm (sagitta rule: the smallest
multiple of 4, at least 8, whose sagitta r (1 - cos(pi / n)) is <= tess_tol_mm). Domain packages add fixtures in
their own modules (@fixture("t_bar")), found lazily through the manifest's extension index.

Placement: every base fixture is centred on the z axis (x and y) and rests on z = 0, like the bracket (a 60 x 40 x 8
plate whose centre of mass is at z = 4); round shapes put a polygon vertex at angle 0, so mesh bounding boxes are
exact. Exact properties are `volume_mm3`, `area_mm2`, the centre of mass `com_x_mm` `com_y_mm` `com_z_mm`, the
number of named `faces` (B-rep faces or mesh label groups), plus `edges` (B-rep) and per-fixture extras (`gap_mm`,
`bodies`, `genus`, `segments`, `chamfer_angle_deg`). Mesh values are polygon-exact formulas of the tessellated shape:
round fixtures are discrete revolutions of a meridian polygon P with n segments, so V = n sin(2 pi / n) Int_P x dA
and A = n sum_edges (x_a + x_b) sin(pi / n) sqrt((x_a - x_b)^2 cos^2(pi / n) + (z_a - z_b)^2).

Base fixtures and their faces:
- cube(size_mm=10), box(x_mm=10, y_mm=20, z_mm=30): <name>.top .bottom .side[+x] .side[-x] .side[+y] .side[-y];
- cylinder(r_mm=5, h_mm=20, segments=None): top bottom wall; sphere(r_mm=10): surface;
- cone(r1_mm=10, r2_mm=0, h_mm=20): bottom (r1) wall top (r2 > 0); torus(major_mm=20, minor_mm=5): surface;
- tube(od_mm=20, id_mm=16, h_mm=20, segments=None): top bottom outer inner; hollow_sphere(ro_mm=10, ri_mm=8): outer inner;
- two_boxes(gap_mm=0.5): two 10 mm cubes box_a (x < 0) and box_b (x > 0), gap_mm apart along x;
- chamfer_block(angle_deg=45, segments=None): a round block, an inverted cone frustum from r 5 at z = 0 out to r 10
  whose surface makes angle_deg with the bed (height 5 tan(angle)), then a cylinder r 10, 10 high: bottom chamfer
  wall top; the mesh reports the facet slope atan(tan(angle) / cos(pi / n)) as chamfer_angle_deg;
- plate_holes(n=4, d_mm=5): a 20n x 20 x 5 plate (plate.top ...) with n through holes hole.wall[k] at x = 20k - 10(n-1);
- prism(n=64, r_mm=10, h_mm=20): the regular n-gon prism (vertices on the circle r): top bottom side[k];
- bracket() [brep]: plate (extrude of 60 x 40, 8 high: plate.start/end/side[n|e|s|w]) with a d10 through hole at
  x = 15 (hole.wall[0]) and r2 fillets on the four vertical edges (round.blend[<edge>]); V 18544.2124, 11 faces,
  27 edges.
"""

from __future__ import annotations

import difflib
import inspect
import math
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, TypeVar

import numpy as np

from cad_for_ai.core.errors import CadError

if TYPE_CHECKING:
    from cad_for_ai.kernel.brep import BrepModel, FaceOrigin
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.model import Model

__all__ = ["BASE_FIXTURES", "FIXTURES", "FixtureSpec", "fixture", "fixture_names", "get_fixture", "sagitta_segments"]

F = TypeVar("F", bound=Callable[..., Any])

# The base fixtures of WP-core with their default parameters (bracket: a 60 x 40 x 8 plate centred at the origin,
# a d10 through hole at x = 15, r2 fillets on the four vertical edges; B-rep only; V 18544.2124 mm3, 11 faces,
# 27 edges).
BASE_FIXTURES: Mapping[str, Mapping[str, Any]] = MappingProxyType(
    {
        "cube": MappingProxyType({"size_mm": 10}),
        "box": MappingProxyType({"x_mm": 10, "y_mm": 20, "z_mm": 30}),
        "cylinder": MappingProxyType({"r_mm": 5, "h_mm": 20, "segments": None}),
        "sphere": MappingProxyType({"r_mm": 10}),
        "cone": MappingProxyType({"r1_mm": 10, "r2_mm": 0, "h_mm": 20}),
        "torus": MappingProxyType({"major_mm": 20, "minor_mm": 5}),
        "tube": MappingProxyType({"od_mm": 20, "id_mm": 16, "h_mm": 20}),
        "hollow_sphere": MappingProxyType({"ro_mm": 10, "ri_mm": 8}),
        "two_boxes": MappingProxyType({"gap_mm": 0.5}),
        "chamfer_block": MappingProxyType({"angle_deg": 45, "segments": None}),
        "plate_holes": MappingProxyType({"n": 4, "d_mm": 5}),
        "prism": MappingProxyType({"n": 64, "r_mm": 10, "h_mm": 20}),
        "bracket": MappingProxyType({}),
    }
)

TESS_TOL_MM = 0.01  # settings.tess_tol_mm default (section 4.13)
_NAME_RE = re.compile(r"[a-z][a-z0-9_]*")
_KERNELS = ("mesh", "brep")


@dataclass(frozen=True)
class FixtureSpec:
    """A registered fixture (what `Registry.extension("fixture", name)` returns)."""

    name: str
    kernels: tuple[str, ...]
    func: Callable[..., Any]  # F(kernel: str, **params) -> (Model, exact: dict[str, float])
    module: str


FIXTURES: dict[str, FixtureSpec] = {}


def fixture(name: str, *, kernels: Sequence[str] = ("mesh", "brep")) -> Callable[[F], F]:
    """Register F(kernel: str, **params) -> (Model, exact: dict[str, float]) as fixture `name`, registered through
    the extension index (4.4); exact holds volume_mm3, area_mm2 and others where meaningful.

    The default kernel is the first of `kernels` that is "mesh", else the first one. Registering the same function
    again is a no-op and a module may replace its own fixture; another module taking the name raises ValueError."""
    problems = []
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        problems.append("the name must match [a-z][a-z0-9_]*")
    kernels = tuple(kernels)
    if not kernels or any(not isinstance(k, str) or not _NAME_RE.fullmatch(k) for k in kernels):
        problems.append("kernels must be model kind names such as 'mesh' and 'brep'")
    if problems:
        raise ValueError(f"fixture({name!r}): " + "; ".join(problems))
    module = str(sys._getframe(1).f_globals.get("__name__", ""))

    def register(func: F) -> F:
        if not callable(func):
            raise TypeError(f"fixture({name!r}) decorates a callable")
        spec = FixtureSpec(name=name, kernels=kernels, func=func, module=module)
        old = FIXTURES.get(name)
        if old is not None and old.module != module:
            raise ValueError(f"fixture {name!r} is already registered by {old.module!r}")
        FIXTURES[name] = spec
        from cad_for_ai.core.extensions import record_extension

        record_extension("fixture", name, spec, module=module)
        return func

    return register


def fixture_names() -> list[str]:
    """The registered fixture names (base fixtures once this module is imported, plus imported domain modules)."""
    return sorted(FIXTURES)


def _spec(name: str) -> FixtureSpec:
    spec = FIXTURES.get(name)
    if spec is not None:
        return spec
    from cad_for_ai.core.extensions import lookup_extension

    found = lookup_extension("fixture", name)
    if isinstance(found, FixtureSpec):
        return found
    try:  # plugin and domain fixtures: lazy owner import through the manifest's extension index
        from cad_for_ai.core.registry import REGISTRY

        found = REGISTRY.extension("fixture", name)
        if isinstance(found, FixtureSpec):
            return found
    except (NotImplementedError, CadError, ImportError, KeyError, LookupError):
        pass
    spec = FIXTURES.get(name)
    if spec is None:
        from cad_for_ai.kernel.model import brief_allowed

        known = fixture_names()
        close = difflib.get_close_matches(str(name), known, n=3, cutoff=0.6)
        allowed = brief_allowed(known, close)
        raise CadError(
            "E_REF_NOT_FOUND",
            f"unknown fixture {name!r}",
            "use a name listed in allowed" if allowed else "check the name (the fixtures are listed in the docs)",
            allowed=allowed,
            did_you_mean=close,
        )
    return spec


def get_fixture(name: str, **params: Any) -> tuple[Model, Mapping[str, float]]:
    """Build fixture `name` (params may include kernel="mesh"|"brep") and return (model, exact properties).

    Parameter values may be strings (from "fixture:tube:od_mm=20"); they are read as numbers ("none" -> None)."""
    spec = _spec(name)
    params = dict(params)
    kernel = params.pop("kernel", None)
    if kernel is None:
        kernel = "mesh" if "mesh" in spec.kernels else spec.kernels[0]
    kernel = str(kernel)
    if kernel not in spec.kernels:
        raise CadError(
            "E_PARAM_RANGE",
            f"fixture {name!r} has no {kernel!r} kernel",
            f"use kernel={spec.kernels[0]}",
            param="kernel",
            allowed=spec.kernels,
            retry={"kernel": spec.kernels[0]},
        )
    if kernel == "brep":
        _require_brep()
    typed = _coerce(spec, params)
    model, exact = spec.func(kernel, **typed)
    return model, MappingProxyType({k: float(v) for k, v in exact.items()})


def _require_brep() -> None:
    import importlib.util

    if importlib.util.find_spec("build123d") is None or importlib.util.find_spec("OCP") is None:
        raise CadError(
            "E_DEP_MISSING",
            "B-rep fixtures need build123d/OCP, which need Python 3.11-3.14",
            "uv venv -p 3.12 && uv pip install cad-for-ai, or use kernel=mesh",
            retry={"kernel": "mesh"},
        )


def _coerce(spec: FixtureSpec, params: Mapping[str, Any]) -> dict[str, Any]:
    sig = inspect.signature(spec.func)
    known = [p for p in sig.parameters if p != "kernel"]
    has_var = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
    unknown = sorted(k for k in params if k not in known)
    if unknown and not has_var:
        raise CadError(
            "E_PARAM_UNKNOWN",
            f"fixture {spec.name!r} has no parameter {', '.join(unknown)}",
            "use the parameters listed in allowed",
            param=unknown[0],
            allowed=known,
            did_you_mean=difflib.get_close_matches(unknown[0], known, n=3, cutoff=0.6),
        )
    out: dict[str, Any] = {}
    for key, value in params.items():
        p = sig.parameters.get(key)
        default = p.default if p is not None and p.default is not inspect.Parameter.empty else None
        annotation = p.annotation if p is not None else inspect.Parameter.empty
        try:
            out[key] = _coerce_value(key, value, default, _integer_param(annotation, default))
        except CadError as err:
            raise CadError(err.code, f"fixture {spec.name!r}: {err.msg}", err.fix) from None
        if isinstance(out[key], str) and _numeric_param(annotation, default):
            raise CadError(
                "E_PARAM_TYPE",
                f"fixture {spec.name!r}: {key} must be a number, not {value!r}",
                "write fixture parameters as fixture:<name>:k=<number>,k=<number>",
            )
    return out


def _numeric_param(annotation: Any, default: Any) -> bool:
    """True for parameters that take numbers (annotated float or int without str, or a numeric default)."""
    if annotation is inspect.Parameter.empty:
        return isinstance(default, (int, float)) and not isinstance(default, bool)
    text = annotation if isinstance(annotation, str) else getattr(annotation, "__name__", str(annotation))
    words = set(re.findall(r"[A-Za-z_]+", text))
    return bool(words & {"int", "float"}) and "str" not in words


def _integer_param(annotation: Any, default: Any) -> bool:
    """True for count parameters (annotated int, e.g. n and segments); sizes annotated float take any number even
    when their default is written as an integer (box z_mm = 30 accepts 20.1)."""
    if annotation is inspect.Parameter.empty:
        return isinstance(default, int) and not isinstance(default, bool)
    text = annotation if isinstance(annotation, str) else getattr(annotation, "__name__", str(annotation))
    words = set(re.findall(r"[A-Za-z_]+", text))
    return "int" in words and "float" not in words


def _coerce_value(key: str, value: Any, default: Any, integer: bool = False) -> Any:
    if isinstance(value, str):
        text = value.strip()
        if text.lower() in ("none", "null", ""):
            return None
        try:
            num = float(text)
        except ValueError:
            return text
        value = num
    if isinstance(value, bool):
        return value
    if isinstance(default, bool):
        return bool(value)
    if integer and isinstance(value, (int, float)):
        if float(value).is_integer():
            return int(value)
        raise CadError("E_PARAM_TYPE", f"{key} must be an integer, not {value!r}", f"pass an integer {key}", param=key)
    if isinstance(value, (int, float)):
        return float(value)
    return value


def _positive(**values: float) -> None:
    bad = [k for k, v in values.items() if v is None or not (math.isfinite(float(v)) and float(v) > 0)]
    if bad:
        raise CadError("E_PARAM_RANGE", f"{', '.join(bad)} must be > 0", "pass positive dimensions", param=bad[0])


def sagitta_segments(r_mm: float, tol_mm: float = TESS_TOL_MM) -> int:
    """The segment count of a circle of radius r: the smallest multiple of 4, at least 8, with sagitta
    r (1 - cos(pi / n)) <= tol_mm."""
    r = float(r_mm)
    if r <= tol_mm:
        return 8
    n = math.ceil(math.pi / math.acos(1.0 - tol_mm / r))
    return max(8, 4 * math.ceil(n / 4))


def _segments(segments: int | None, r_mm: float) -> int:
    if segments is None:
        return sagitta_segments(r_mm)
    n = int(segments)
    if n < 3:
        raise CadError(
            "E_PARAM_RANGE", f"segments must be >= 3, not {segments!r}", "pass segments >= 3", param="segments"
        )
    return n


# --- mesh construction -----------------------------------------------------------------------------------------------


def _mesh_model(verts: np.ndarray, tris: np.ndarray, labels: np.ndarray, names: Mapping[int, str]) -> MeshModel:
    from cad_for_ai.kernel.brep import _manifold_from_arrays
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable

    return MeshModel(manifold=_manifold_from_arrays(verts, tris, labels), names=NameTable(dict(names)))


def _wrap_manifold(m: Any, names: Mapping[int, str]) -> MeshModel:
    import manifold3d

    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable

    if m.status() != manifold3d.Error.NoError:
        raise CadError("E_GEOM_OP_FAILED", f"fixture mesh is invalid ({m.status().name})", "report it")
    return MeshModel(manifold=m, names=NameTable(dict(names)))


def _labelled_manifold(verts: np.ndarray, tris: np.ndarray, labels: np.ndarray) -> Any:
    from cad_for_ai.kernel.brep import _manifold_from_arrays

    return _manifold_from_arrays(verts, tris, labels)


def _box_arrays(lo: Sequence[float], hi: Sequence[float], label0: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """8 vertices, 12 outward triangles, labels label0 + (top, bottom, +x, -x, +y, -y) = +0 .. +5."""
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    v = np.array(
        [
            [x0, y0, z0],
            [x1, y0, z0],
            [x1, y1, z0],
            [x0, y1, z0],
            [x0, y0, z1],
            [x1, y0, z1],
            [x1, y1, z1],
            [x0, y1, z1],
        ],
        dtype=float,
    )
    quads = [
        ((4, 5, 6, 7), 0),  # top +z
        ((0, 3, 2, 1), 1),  # bottom -z
        ((1, 2, 6, 5), 2),  # +x
        ((0, 4, 7, 3), 3),  # -x
        ((3, 7, 6, 2), 4),  # +y
        ((0, 1, 5, 4), 5),  # -y
    ]
    tris, labels = [], []
    for (a, b, c, d), k in quads:
        tris += [(a, b, c), (a, c, d)]
        labels += [label0 + k, label0 + k]
    return v, np.array(tris, dtype=np.int64), np.array(labels, dtype=np.int64)


_BOX_ROLES = ("top", "bottom", "side[+x]", "side[-x]", "side[+y]", "side[-y]")


def _box_names(feature: str, label0: int) -> dict[int, str]:
    return {label0 + k: f"{feature}.{r}" for k, r in enumerate(_BOX_ROLES)}


def _revolve_arrays(
    profile: Sequence[tuple[float, float]], roles: Sequence[int], n: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A discrete revolution about z: profile = closed (x, z) polygon, counter-clockwise in the (x, z) plane, x >= 0
    (x == 0 on the axis); roles[i] = label of the faces swept by edge i (profile[i] -> profile[i + 1])."""
    theta = 2.0 * math.pi * np.arange(n) / n
    ring_start: list[int] = []
    verts: list[np.ndarray] = []
    count = 0
    for x, z in profile:
        ring_start.append(count)
        if x == 0.0:
            verts.append(np.array([[0.0, 0.0, z]]))
            count += 1
        else:
            verts.append(np.column_stack([x * np.cos(theta), x * np.sin(theta), np.full(n, z)]))
            count += n
    tris: list[tuple[int, int, int]] = []
    labels: list[int] = []
    m = len(profile)
    for i in range(m):
        a, b = i, (i + 1) % m
        xa, xb = profile[a][0], profile[b][0]
        if xa == 0.0 and xb == 0.0:
            continue

        def vid(k: int, j: int) -> int:
            return ring_start[k] if profile[k][0] == 0.0 else ring_start[k] + (j % n)

        for j in range(n):
            t1 = (vid(a, j), vid(a, j + 1), vid(b, j))
            t2 = (vid(b, j), vid(a, j + 1), vid(b, j + 1))
            for t in (t1, t2):
                if len(set(t)) == 3:
                    tris.append(t)
                    labels.append(roles[i])
    return np.vstack(verts), np.array(tris, dtype=np.int64), np.array(labels, dtype=np.int64)


def _revolve_exact(profile: Sequence[tuple[float, float]], n: int) -> dict[str, float]:
    """Polygon-exact volume, area and centre-of-mass height of the discrete revolution of `profile`."""
    m = len(profile)
    mx = mxz = 0.0  # Int_P x dA and Int_P x z dA (Green)
    area = 0.0
    half = math.pi / n
    for i in range(m):
        xa, za = profile[i]
        xb, zb = profile[(i + 1) % m]
        cross = xa * zb - xb * za
        mx += (xa + xb) * cross / 6.0
        mxz += cross * (xa * zb + 2 * xa * za + 2 * xb * zb + xb * za) / 24.0
        h = math.sqrt((xa - xb) ** 2 * math.cos(half) ** 2 + (za - zb) ** 2)
        area += (xa + xb) * math.sin(half) * h
    return {
        "volume_mm3": n * math.sin(2.0 * math.pi / n) * mx,
        "area_mm2": n * area,
        "com_x_mm": 0.0,
        "com_y_mm": 0.0,
        "com_z_mm": mxz / mx,
    }


def _revolve_mesh(
    feature: str, profile: Sequence[tuple[float, float]], roles: Sequence[str], n: int
) -> tuple[MeshModel, dict[str, float]]:
    role_ids: dict[str, int] = {}
    for r in roles:
        role_ids.setdefault(r, len(role_ids) + 1)
    v, t, lab = _revolve_arrays(profile, [role_ids[r] for r in roles], n)
    model = _mesh_model(v, t, lab, {i: f"{feature}.{r}" for r, i in role_ids.items() if r})
    exact = _revolve_exact(profile, n)
    exact["faces"] = float(len([r for r in role_ids if r]))
    exact["segments"] = float(n)
    return model, exact


def _polygon_area(n: int, r: float) -> float:
    return 0.5 * n * r * r * math.sin(2.0 * math.pi / n)


def _polygon_perimeter(n: int, r: float) -> float:
    return 2.0 * n * r * math.sin(math.pi / n)


def _arc_points(r: float, z0: float, z1: float, k: int) -> list[tuple[float, float]]:
    """Meridian of a sphere of radius r centred at height c = (z0 + z1) / 2, from the south pole to the north pole
    (k segments, poles included)."""
    c = 0.5 * (z0 + z1)
    pts = [(r * math.sin(math.pi * j / k), c - r * math.cos(math.pi * j / k)) for j in range(k + 1)]
    pts[0], pts[-1] = (0.0, z0), (0.0, z1)  # the poles lie exactly on the axis
    return pts


# --- B-rep construction ----------------------------------------------------------------------------------------------


def _normal_roles(prefix_sides: bool = True) -> Callable[[int, Any, FaceOrigin], tuple[str, str | None] | None]:
    """Roles of box-like faces by outward normal; cylinders and cones by type."""

    def roles(i: int, face: Any, origin: FaceOrigin) -> tuple[str, str | None] | None:
        from cad_for_ai.kernel.brep import _face_props

        p = _face_props(face, i, None)
        if p.type == "plane" and p.normal is not None:
            n = p.normal
            k = int(np.argmax(np.abs(n)))
            if k == 2:
                return ("top", None) if n[2] > 0 else ("bottom", None)
            if prefix_sides:
                return ("side", ("+" if n[k] > 0 else "-") + "xyz"[k])
            return None
        if p.type in ("cyl", "cone"):
            return ("wall", None)
        if p.type in ("sphere", "torus"):
            return ("surface", None)
        return None

    return roles


def _brep(shape: Any, feature: str, roles: Callable[..., Any]) -> BrepModel:
    from cad_for_ai.kernel.brep import BrepModel

    return BrepModel.from_shape(shape, feature=feature, roles=roles)


def _counts(faces: int, edges: int) -> dict[str, float]:
    """The closed-form B-rep face and edge counts (seams count; degenerate edges do not)."""
    return {"faces": float(faces), "edges": float(edges)}


def _box_brep(feature: str, x: float, y: float, z: float) -> BrepModel:
    from build123d import Align, Box

    return _brep(Box(x, y, z, align=(Align.CENTER, Align.CENTER, Align.MIN)), feature, _normal_roles())


# --- base fixtures ---------------------------------------------------------------------------------------------------


def _box_fixture(feature: str, kernel: str, x: float, y: float, z: float) -> tuple[Model, dict[str, float]]:
    _positive(x_mm=x, y_mm=y, z_mm=z)
    exact = {
        "volume_mm3": x * y * z,
        "area_mm2": 2.0 * (x * y + y * z + x * z),
        "com_x_mm": 0.0,
        "com_y_mm": 0.0,
        "com_z_mm": z / 2.0,
        "faces": 6.0,
    }
    if kernel == "brep":
        model = _box_brep(feature, x, y, z)
        exact.update(_counts(6, 12))
        return model, exact
    v, t, lab = _box_arrays((-x / 2, -y / 2, 0.0), (x / 2, y / 2, z), 1)
    return _mesh_model(v, t, lab, _box_names(feature, 1)), exact


@fixture("cube")
def _cube(kernel: str, size_mm: float = 10) -> tuple[Model, dict[str, float]]:
    """A cube of edge size_mm: V = s^3, A = 6 s^2."""
    return _box_fixture("cube", kernel, size_mm, size_mm, size_mm)


@fixture("box")
def _box(kernel: str, x_mm: float = 10, y_mm: float = 20, z_mm: float = 30) -> tuple[Model, dict[str, float]]:
    """A box x by y by z: V = x y z, A = 2 (x y + y z + x z)."""
    return _box_fixture("box", kernel, x_mm, y_mm, z_mm)


@fixture("cylinder")
def _cylinder(kernel: str, r_mm: float = 5, h_mm: float = 20, segments: int | None = None) -> tuple[Model, dict]:
    """A cylinder: V = pi r^2 h, A = 2 pi r^2 + 2 pi r h (B-rep); the n-gon prism inscribed in r (mesh)."""
    _positive(r_mm=r_mm, h_mm=h_mm)
    r, h = float(r_mm), float(h_mm)
    if kernel == "brep":
        from build123d import Align, Cylinder

        model = _brep(Cylinder(r, h, align=(Align.CENTER, Align.CENTER, Align.MIN)), "cylinder", _normal_roles())
        exact = {
            "volume_mm3": math.pi * r * r * h,
            "area_mm2": 2 * math.pi * r * r + 2 * math.pi * r * h,
            "com_x_mm": 0.0,
            "com_y_mm": 0.0,
            "com_z_mm": h / 2,
            **_counts(3, 3),  # top, bottom, wall; two circles and the seam
        }
        return model, exact
    n = _segments(segments, r)
    return _revolve_mesh("cylinder", [(0.0, 0.0), (r, 0.0), (r, h), (0.0, h)], ["bottom", "wall", "top", ""], n)


@fixture("sphere")
def _sphere(kernel: str, r_mm: float = 10) -> tuple[Model, dict[str, float]]:
    """A sphere resting on z = 0 (centre z = r): V = 4/3 pi r^3, A = 4 pi r^2 (B-rep); a UV sphere with n
    segments around and n/2 bands (mesh)."""
    _positive(r_mm=r_mm)
    r = float(r_mm)
    if kernel == "brep":
        from build123d import Pos, Sphere

        model = _brep(Pos(0, 0, r) * Sphere(r), "sphere", _normal_roles())
        exact = {
            "volume_mm3": 4.0 / 3.0 * math.pi * r**3,
            "area_mm2": 4.0 * math.pi * r * r,
            "com_x_mm": 0.0,
            "com_y_mm": 0.0,
            "com_z_mm": r,
            **_counts(1, 1),  # one face, the seam (the poles are degenerate)
        }
        return model, exact
    n = sagitta_segments(r)
    arc = _arc_points(r, 0.0, 2 * r, n // 2)
    profile = [*arc]  # south pole -> north pole on x > 0, then down the axis (closing edge)
    roles = ["surface"] * (len(arc) - 1) + [""]
    return _revolve_mesh("sphere", profile, roles, n)


@fixture("cone")
def _cone(kernel: str, r1_mm: float = 10, r2_mm: float = 0, h_mm: float = 20) -> tuple[Model, dict[str, float]]:
    """A cone frustum, r1 at z = 0 and r2 at z = h: V = pi h / 3 (r1^2 + r1 r2 + r2^2), A = pi (r1^2 + r2^2) +
    pi (r1 + r2) sqrt(h^2 + (r1 - r2)^2), com z = h (r1^2 + 2 r1 r2 + 3 r2^2) / (4 (r1^2 + r1 r2 + r2^2))."""
    _positive(r1_mm=r1_mm, h_mm=h_mm)
    r1, r2, h = float(r1_mm), float(r2_mm), float(h_mm)
    if r2 < 0:
        raise CadError("E_PARAM_RANGE", "r2_mm must be >= 0", "pass r2_mm >= 0", param="r2_mm")
    if kernel == "brep":
        from build123d import Align, Cone

        model = _brep(Cone(r1, r2, h, align=(Align.CENTER, Align.CENTER, Align.MIN)), "cone", _normal_roles())
        s = math.sqrt(h * h + (r1 - r2) ** 2)
        q = r1 * r1 + r1 * r2 + r2 * r2
        exact = {
            "volume_mm3": math.pi * h / 3 * q,
            "area_mm2": math.pi * (r1 * r1 + r2 * r2) + math.pi * (r1 + r2) * s,
            "com_x_mm": 0.0,
            "com_y_mm": 0.0,
            "com_z_mm": h * (r1 * r1 + 2 * r1 * r2 + 3 * r2 * r2) / (4 * q),
            **(_counts(3, 3) if r2 > 0 else _counts(2, 2)),
        }
        return model, exact
    n = sagitta_segments(max(r1, r2))
    if r2 > 0:
        return _revolve_mesh("cone", [(0.0, 0.0), (r1, 0.0), (r2, h), (0.0, h)], ["bottom", "wall", "top", ""], n)
    return _revolve_mesh("cone", [(0.0, 0.0), (r1, 0.0), (0.0, h)], ["bottom", "wall", ""], n)


@fixture("torus")
def _torus(kernel: str, major_mm: float = 20, minor_mm: float = 5) -> tuple[Model, dict[str, float]]:
    """A torus resting on z = 0: V = 2 pi^2 R r^2, A = 4 pi^2 R r (B-rep); mesh: n_major x n_minor quads,
    V = n sin(2 pi / n) A_P R with A_P the minor polygon area (Pappus for the discrete revolution)."""
    _positive(major_mm=major_mm, minor_mm=minor_mm)
    big, r = float(major_mm), float(minor_mm)
    if r >= big:
        raise CadError("E_PARAM_RANGE", "minor_mm must be < major_mm", "pass minor_mm < major_mm", param="minor_mm")
    if kernel == "brep":
        from build123d import Pos, Torus

        model = _brep(Pos(0, 0, r) * Torus(big, r), "torus", _normal_roles())
        exact = {
            "volume_mm3": 2 * math.pi**2 * big * r * r,
            "area_mm2": 4 * math.pi**2 * big * r,
            "com_x_mm": 0.0,
            "com_y_mm": 0.0,
            "com_z_mm": r,
            **_counts(1, 2),  # one face, two seams
        }
        return model, exact
    n = sagitta_segments(big + r)
    k = sagitta_segments(r)
    profile = [
        (big + r * math.cos(2 * math.pi * j / k - math.pi / 2), r + r * math.sin(2 * math.pi * j / k - math.pi / 2))
        for j in range(k)
    ]
    return _revolve_mesh("torus", profile, ["surface"] * k, n)


@fixture("tube")
def _tube(
    kernel: str, od_mm: float = 20, id_mm: float = 16, h_mm: float = 20, segments: int | None = None
) -> tuple[Model, dict[str, float]]:
    """A tube: V = pi (ro^2 - ri^2) h, A = 2 pi (ro^2 - ri^2) + 2 pi (ro + ri) h."""
    _positive(od_mm=od_mm, id_mm=id_mm, h_mm=h_mm)
    ro, ri, h = float(od_mm) / 2, float(id_mm) / 2, float(h_mm)
    if ri >= ro:
        raise CadError("E_PARAM_RANGE", "id_mm must be < od_mm", "pass id_mm < od_mm", param="id_mm")
    if kernel == "brep":
        from build123d import Align, Cylinder

        al = (Align.CENTER, Align.CENTER, Align.MIN)

        def roles(i: int, face: Any, origin: Any) -> tuple[str, str | None] | None:
            from cad_for_ai.kernel.brep import _face_props

            p = _face_props(face, i, None)
            if p.type == "cyl":
                return ("outer", None) if p.convex else ("inner", None)
            return _normal_roles()(i, face, origin)

        model = _brep(Cylinder(ro, h, align=al) - Cylinder(ri, h, align=al), "tube", roles)
        exact = {
            "volume_mm3": math.pi * (ro * ro - ri * ri) * h,
            "area_mm2": 2 * math.pi * (ro * ro - ri * ri) + 2 * math.pi * (ro + ri) * h,
            "com_x_mm": 0.0,
            "com_y_mm": 0.0,
            "com_z_mm": h / 2,
            **_counts(4, 6),  # four circles and two seams
        }
        return model, exact
    n = _segments(segments, ro)
    profile = [(ri, 0.0), (ro, 0.0), (ro, h), (ri, h)]
    return _revolve_mesh("tube", profile, ["bottom", "outer", "top", "inner"], n)


@fixture("hollow_sphere")
def _hollow_sphere(kernel: str, ro_mm: float = 10, ri_mm: float = 8) -> tuple[Model, dict[str, float]]:
    """A sphere with a concentric spherical void, resting on z = 0: V = 4/3 pi (ro^3 - ri^3), A = 4 pi (ro^2 + ri^2)."""
    _positive(ro_mm=ro_mm, ri_mm=ri_mm)
    ro, ri = float(ro_mm), float(ri_mm)
    if ri >= ro:
        raise CadError("E_PARAM_RANGE", "ri_mm must be < ro_mm", "pass ri_mm < ro_mm", param="ri_mm")
    if kernel == "brep":
        from build123d import Pos, Sphere

        def roles(i: int, face: Any, origin: Any) -> tuple[str, str | None]:
            from cad_for_ai.kernel.brep import _face_props

            return ("outer", None) if _face_props(face, i, None).convex else ("inner", None)

        model = _brep(Pos(0, 0, ro) * (Sphere(ro) - Sphere(ri)), "hollow_sphere", roles)
        exact = {
            "volume_mm3": 4.0 / 3.0 * math.pi * (ro**3 - ri**3),
            "area_mm2": 4.0 * math.pi * (ro * ro + ri * ri),
            "com_x_mm": 0.0,
            "com_y_mm": 0.0,
            "com_z_mm": ro,
            **_counts(2, 2),
        }
        return model, exact
    n = sagitta_segments(ro)
    outer = _arc_points(ro, 0.0, 2 * ro, n // 2)  # south -> north, x >= 0
    inner = _arc_points(ri, ro - ri, ro + ri, n // 2)[::-1]  # north -> south (reversed: the void)
    profile = [*outer, *inner]
    roles = ["outer"] * (len(outer) - 1) + [""] + ["inner"] * (len(inner) - 1) + [""]
    return _revolve_mesh("hollow_sphere", profile, roles, n)


@fixture("two_boxes")
def _two_boxes(kernel: str, gap_mm: float = 0.5) -> tuple[Model, dict[str, float]]:
    """Two 10 mm cubes box_a (x from -10 - g/2 to -g/2) and box_b (x from g/2 to 10 + g/2), gap g apart along x:
    V = 2000, A = 1200, min gap = g, 2 bodies."""
    _positive(gap_mm=gap_mm)
    g = float(gap_mm)
    exact = {
        "volume_mm3": 2000.0,
        "area_mm2": 1200.0,
        "com_x_mm": 0.0,
        "com_y_mm": 0.0,
        "com_z_mm": 5.0,
        "gap_mm": g,
        "bodies": 2.0,
        "faces": 12.0,
    }
    lo_a, hi_a = (-10.0 - g / 2, -5.0, 0.0), (-g / 2, 5.0, 10.0)
    lo_b, hi_b = (g / 2, -5.0, 0.0), (10.0 + g / 2, 5.0, 10.0)
    if kernel == "brep":
        from build123d import Box, Compound, Pos

        from cad_for_ai.kernel.brep import BrepModel
        from cad_for_ai.kernel.names import NameTable

        a = Pos(-5.0 - g / 2, 0, 5.0) * Box(10, 10, 10)
        b = Pos(5.0 + g / 2, 0, 5.0) * Box(10, 10, 10)
        comp = Compound([a, b])
        tmp = BrepModel.from_shape(comp, feature="box_a", roles=_normal_roles())
        names = {}
        for i in range(len(tmp.faces())):
            p = tmp.face_props(i)
            feature = "box_a" if p.centroid_mm[0] < 0 else "box_b"
            names[i] = feature + "." + str(tmp.names.name(i)).split(".", 1)[1]
        model = BrepModel(shape=tmp.shape, names=NameTable(names))
        exact.update(_counts(12, 24))
        return model, exact
    va, ta, la = _box_arrays(lo_a, hi_a, 1)
    vb, tb, lb = _box_arrays(lo_b, hi_b, 7)
    verts = np.vstack([va, vb])
    tris = np.vstack([ta, tb + len(va)])
    labels = np.concatenate([la, lb])
    return _mesh_model(verts, tris, labels, {**_box_names("box_a", 1), **_box_names("box_b", 7)}), exact


@fixture("chamfer_block")
def _chamfer_block(kernel: str, angle_deg: float = 45, segments: int | None = None) -> tuple[Model, dict[str, float]]:
    """A round block on an inverted chamfer (overhang test): cone frustum from r0 = 5 at z = 0 to R = 10 at
    hc = 5 tan(angle), then a cylinder R 10 high. B-rep: V = pi hc / 3 (R^2 + R r0 + r0^2) + pi R^2 10,
    A = pi r0^2 + pi (R + r0) 5 / cos(angle) + 2 pi R 10 + pi R^2, chamfer_angle_deg = angle (to the bed)."""
    a = float(angle_deg)
    if not 0.0 < a < 90.0:
        raise CadError("E_PARAM_RANGE", "angle_deg must lie in (0, 90)", "pass 45", param="angle_deg")
    r0, big, height = 5.0, 10.0, 10.0
    hc = (big - r0) * math.tan(math.radians(a))
    if kernel == "brep":
        from build123d import Align, Cone, Cylinder, Pos

        al = (Align.CENTER, Align.CENTER, Align.MIN)
        shape = Cone(r0, big, hc, align=al) + Pos(0, 0, hc) * Cylinder(big, height, align=al)

        def roles(i: int, face: Any, origin: Any) -> tuple[str, str | None] | None:
            from cad_for_ai.kernel.brep import _face_props

            if _face_props(face, i, None).type == "cone":
                return ("chamfer", None)
            return _normal_roles()(i, face, origin)

        model = _brep(shape, "chamfer_block", roles)
        v_cone = math.pi * hc / 3 * (big * big + big * r0 + r0 * r0)
        v_cyl = math.pi * big * big * height
        z_cone = hc * (r0 * r0 + 2 * r0 * big + 3 * big * big) / (4 * (r0 * r0 + r0 * big + big * big))
        exact = {
            "volume_mm3": v_cone + v_cyl,
            "area_mm2": math.pi * r0 * r0
            + math.pi * (big + r0) * (big - r0) / math.cos(math.radians(a))
            + 2 * math.pi * big * height
            + math.pi * big * big,
            "com_x_mm": 0.0,
            "com_y_mm": 0.0,
            "com_z_mm": (v_cone * z_cone + v_cyl * (hc + height / 2)) / (v_cone + v_cyl),
            "chamfer_angle_deg": a,
            **_counts(4, 5),  # three circles and the two seams of the cone and the wall
        }
        return model, exact
    n = _segments(segments, big)
    profile = [(0.0, 0.0), (r0, 0.0), (big, hc), (big, hc + height), (0.0, hc + height)]
    model, exact = _revolve_mesh("chamfer_block", profile, ["bottom", "chamfer", "wall", "top", ""], n)
    exact["chamfer_angle_deg"] = math.degrees(math.atan(math.tan(math.radians(a)) / math.cos(math.pi / n)))
    return model, exact


@fixture("plate_holes")
def _plate_holes(kernel: str, n: int = 4, d_mm: float = 5) -> tuple[Model, dict[str, float]]:
    """A 20n x 20 x 5 plate with n through holes of diameter d at x = 20k - 10(n - 1), y = 0:
    V = L W T - n pi d^2 / 4 T, A = 2 (L W - n pi d^2 / 4) + 2 (L + W) T + n pi d T (B-rep; mesh: n_seg-gons),
    genus n."""
    holes = int(n)
    if holes < 1:
        raise CadError("E_PARAM_RANGE", "n must be >= 1", "pass n >= 1", param="n")
    _positive(d_mm=d_mm)
    d = float(d_mm)
    if d >= 19.0:
        raise CadError("E_PARAM_RANGE", "d_mm must be < 19 (holes are 20 mm apart)", "pass d_mm < 19", param="d_mm")
    length, width, t = 20.0 * holes, 20.0, 5.0
    xs = [20.0 * k - 10.0 * (holes - 1) for k in range(holes)]
    r = d / 2
    base = {"com_x_mm": 0.0, "com_y_mm": 0.0, "com_z_mm": t / 2, "genus": float(holes), "faces": float(6 + holes)}
    if kernel == "brep":
        from build123d import Align, Box, Cylinder, Pos

        al = (Align.CENTER, Align.CENTER, Align.MIN)
        shape = Box(length, width, t, align=al)
        for x in xs:
            shape = shape - Pos(x, 0, 0) * Cylinder(r, t, align=al)

        def roles(i: int, face: Any, origin: Any) -> tuple[str, str | None] | None:
            from cad_for_ai.kernel.brep import _face_props

            p = _face_props(face, i, None)
            if p.type == "cyl" and p.axis_point_mm is not None:
                k = min(range(holes), key=lambda j: abs(xs[j] - p.axis_point_mm[0]))  # type: ignore[index]
                return ("wall", str(k))
            return _normal_roles()(i, face, origin)

        plate = _brep(shape, "plate", roles)
        names = {}
        for i in range(len(plate.faces())):
            nm = str(plate.names.name(i))
            names[i] = nm.replace("plate.wall", "hole.wall") if nm.startswith("plate.wall") else nm
        from cad_for_ai.kernel.brep import BrepModel
        from cad_for_ai.kernel.names import NameTable

        model = BrepModel(shape=plate.shape, names=NameTable(names))
        exact = {
            "volume_mm3": length * width * t - holes * math.pi * r * r * t,
            "area_mm2": 2 * (length * width - holes * math.pi * r * r)
            + 2 * (length + width) * t
            + holes * math.pi * d * t,
            **base,
            **_counts(6 + holes, 12 + 3 * holes),
        }
        return model, exact
    seg = sagitta_segments(r)
    v, tr, lab = _box_arrays((-length / 2, -width / 2, 0.0), (length / 2, width / 2, t), 1)
    plate = _labelled_manifold(v, tr, lab)
    names = _box_names("plate", 1)
    for k, x in enumerate(xs):
        label = 7 + k
        cv, ct, cl = _revolve_arrays([(0.0, -1.0), (r, -1.0), (r, t + 1.0), (0.0, t + 1.0)], [0, label, 0, 0], seg)
        cv[:, 0] += x
        cyl = _labelled_manifold(cv, ct, cl)
        plate = plate - cyl
        names[label] = f"hole.wall[{k}]"
    model = _wrap_manifold(plate, names)
    exact = {
        "volume_mm3": length * width * t - holes * _polygon_area(seg, r) * t,
        "area_mm2": 2 * (length * width - holes * _polygon_area(seg, r))
        + 2 * (length + width) * t
        + holes * _polygon_perimeter(seg, r) * t,
        **base,
        "segments": float(seg),
    }
    return model, exact


@fixture("prism")
def _prism(kernel: str, n: int = 64, r_mm: float = 10, h_mm: float = 20) -> tuple[Model, dict[str, float]]:
    """The regular n-gon prism (vertices on the circle r, one at angle 0): V = n/2 r^2 sin(2 pi / n) h,
    A = n r^2 sin(2 pi / n) + 2 n r sin(pi / n) h; faces top, bottom, side[k] (k = 0..n-1 counter-clockwise from
    the facet after angle 0)."""
    sides = int(n)
    if sides < 3:
        raise CadError("E_PARAM_RANGE", "n must be >= 3", "pass n >= 3", param="n")
    _positive(r_mm=r_mm, h_mm=h_mm)
    r, h = float(r_mm), float(h_mm)
    exact = {
        "volume_mm3": _polygon_area(sides, r) * h,
        "area_mm2": 2 * _polygon_area(sides, r) + _polygon_perimeter(sides, r) * h,
        "com_x_mm": 0.0,
        "com_y_mm": 0.0,
        "com_z_mm": h / 2,
        "faces": float(sides + 2),
    }
    if kernel == "brep":
        from build123d import Polygon, extrude

        pts = [(r * math.cos(2 * math.pi * j / sides), r * math.sin(2 * math.pi * j / sides)) for j in range(sides)]
        shape = extrude(Polygon(*pts, align=None), h)

        def roles(i: int, face: Any, origin: Any) -> tuple[str, str | None] | None:
            from cad_for_ai.kernel.brep import _face_props

            p = _face_props(face, i, None)
            nz = p.normal[2] if p.normal is not None else 0.0
            if abs(nz) > 0.5:
                return ("top", None) if nz > 0 else ("bottom", None)
            ang = math.atan2(p.normal[1], p.normal[0]) % (2 * math.pi) if p.normal is not None else 0.0
            return ("side", str(round(ang / (2 * math.pi / sides) - 0.5) % sides))

        model = _brep(shape, "prism", roles)
        exact.update(_counts(sides + 2, 3 * sides))
        return model, exact
    theta = 2 * math.pi * np.arange(sides) / sides
    ring = np.column_stack([r * np.cos(theta), r * np.sin(theta)])
    verts = np.vstack(
        [np.column_stack([ring, np.zeros(sides)]), np.column_stack([ring, np.full(sides, h)]), [[0, 0, 0], [0, 0, h]]]
    )
    cb, ct = 2 * sides, 2 * sides + 1
    tris, labels = [], []
    for j in range(sides):
        k = (j + 1) % sides
        tris += [(cb, k, j), (ct, sides + j, sides + k), (j, k, sides + k), (j, sides + k, sides + j)]
        labels += [1, 2, 3 + j, 3 + j]
    names = {1: "prism.bottom", 2: "prism.top", **{3 + j: f"prism.side[{j}]" for j in range(sides)}}
    return _mesh_model(verts, np.array(tris), np.array(labels), names), exact


@fixture("review_pair", kernels=("mesh",))
def _review_pair(kernel: str) -> tuple[Model, dict[str, float]]:
    """Two boxes with a passing clearance, a dimension to report and an advisory volume limit."""
    from cad_for_ai.kernel.model import Intent

    pair, exact = _two_boxes(kernel)
    intents = (
        Intent("spacing", "clearance", ("faces(of=box_a)", "faces(of=box_b)"), {"min_gap_mm": 0.3}),
        Intent("width", "dimension", ("box_a.side[-x]", "box_b.side[+x]"), {}),
        Intent(
            "bulk",
            "assert",
            (),
            {"op": "measure.summary", "assert": ["volume_mm3 <= 1900"], "sev": "warn"},
        ),
    )
    return pair.evolve(intents=intents, tags={"support": "box_a.top"}), {**exact, "span_mm": 20.5}


@fixture("asm_slide", kernels=("asm",))
def _asm_slide(kernel: str) -> tuple[Model, dict[str, float]]:
    """Two PLA cubes of side 10 mm. Advance the slider toward the stop by q mm for a 4.5 - q mm gap."""
    from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef

    cube, _ = _cube("mesh")
    place = np.eye(4)
    place[0, 3] = 14.5
    names = ("stop", "slider")
    asm = AsmModel(
        parts={name: PartRef(cube.version_hash(), name, "material:pla") for name in names},
        placements={"slider": place},
        joints=(Joint("travel", "prismatic", "stop", "slider", (0.0, 0.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 4.0)),),
    ).with_parts(dict.fromkeys(names, cube))
    return asm, {"volume_mm3": 2000, "parts": 2, "gap_mm": 4.5, "min_gap_mm": 0.5}


@fixture("asm_hinge", kernels=("asm",))
def _asm_hinge(kernel: str, lid_mm: float = 4.0) -> tuple[Model, dict[str, float]]:
    """A two-part assembly with materials and a revolute joint (mesh parts attached in memory): base, a 40 x 40 x 10
    box (x, y from -20 to 20, z 0..10) of material:pla, and lid, a 40 x 40 x t box (t = lid_mm) placed on the base's
    top (z 10..10 + t) of material:petg, hinged on the joint "hinge" about -y at the base's top back edge
    (x = -20, z = 10), range 0..110 deg. V = 16000 + 1600 t, parts 2, lid com z = 10 + t / 2 at the home pose."""
    _positive(lid_mm=lid_mm)
    t = float(lid_mm)
    from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef

    base = _mesh_model(*_box_arrays((-20.0, -20.0, 0.0), (20.0, 20.0, 10.0), 1), _box_names("base", 1))
    lid = _mesh_model(*_box_arrays((-20.0, -20.0, 0.0), (20.0, 20.0, t), 1), _box_names("lid", 1))
    place = np.eye(4)
    place[2, 3] = 10.0
    asm = AsmModel(
        parts={
            "base": PartRef(base.version_hash(), "base", "material:pla"),
            "lid": PartRef(lid.version_hash(), "lid", "material:petg"),
        },
        placements={"lid": place},
        joints=(Joint("hinge", "revolute", "base", "lid", (-20.0, 0.0, 10.0), (0.0, -1.0, 0.0), (0.0, 110.0)),),
    ).with_parts({"base": base, "lid": lid})
    exact = {"volume_mm3": 16000.0 + 1600.0 * t, "parts": 2.0, "lid_com_z_mm": 10.0 + t / 2}
    return asm, exact


@fixture("bracket", kernels=("brep",))
def _bracket(kernel: str) -> tuple[Model, dict[str, float]]:
    """The bracket recipe: plate = extrude of a 60 x 40 rectangle (edges n e s w) by 8, hole = a d10 through hole at
    (15, 0), round = r2 fillets on the four vertical outer edges. V = 60 40 8 - 25 pi 8 - 4 (4 - pi) 8 =
    19072 - 168 pi = 18544.2124, A = 6240 + 70 pi, com x = -3000 pi / V = -0.508233, 11 faces, 27 edges."""
    model = build_bracket()
    volume = 19072.0 - 168.0 * math.pi
    exact = {
        "volume_mm3": volume,
        "area_mm2": 6240.0 + 70.0 * math.pi,
        "com_x_mm": -3000.0 * math.pi / volume,
        "com_y_mm": 0.0,
        "com_z_mm": 4.0,
        **_counts(11, 27),
    }
    return model, exact


def build_bracket(
    hole_x_mm: float = 15.0, fillet_mm: float = 2.0, holes: Sequence[tuple[float, float]] | None = None
) -> BrepModel:
    """The bracket built feature by feature with history naming: plate (extrude 60 x 40 x 8 on z = 0, roles
    start end side[n|e|s|w]), hole (d10 through holes at `holes`, default [(hole_x_mm, 0)], roles wall[i]) and round
    (r fillet_mm on the vertical outer edges, roles blend[<edge name>]). Used by the bracket fixture and by the
    naming tests (moved hole, other radius, more holes)."""
    from build123d import Align, Cylinder, Pos, Rectangle, extrude, fillet

    from cad_for_ai.kernel.brep import BrepModel, _face_props

    positions = list(holes) if holes is not None else [(float(hole_x_mm), 0.0)]

    def plate_roles(i: int, face: Any, origin: Any) -> tuple[str, str | None]:
        p = _face_props(face, i, None)
        nx, ny, nz = p.normal if p.normal is not None else (0.0, 0.0, 0.0)
        if abs(nz) > 0.5:
            return ("end", None) if nz > 0 else ("start", None)
        if abs(nx) >= abs(ny):
            return ("side", "e") if nx > 0 else ("side", "w")
        return ("side", "n") if ny > 0 else ("side", "s")

    def hole_roles(i: int, face: Any, origin: Any) -> tuple[str, str | None] | None:
        p = _face_props(face, i, None)
        if p.type != "cyl" or p.axis_point_mm is None:
            return None
        c = p.axis_point_mm
        k = min(range(len(positions)), key=lambda j: math.dist(positions[j], c[:2]))
        return ("wall", str(k))

    def blend_roles(i: int, face: Any, origin: Any) -> tuple[str, str | None] | None:
        if origin.kind == "generated" and origin.from_kind == "edge":
            return ("blend", origin.from_name)
        return None

    plate_shape = extrude(Rectangle(60, 40), 8)
    plate = BrepModel.from_shape(plate_shape, feature="plate", roles=plate_roles)
    tool = None
    for x, y in positions:
        cyl = Pos(x, y, 0) * Cylinder(5, 8, align=(Align.CENTER, Align.CENTER, Align.MIN))
        tool = cyl if tool is None else tool + cyl
    holed_shape = plate_shape - tool
    holed = plate.derive(holed_shape, holed_shape._history, feature="hole", roles=hole_roles)
    vertical = [
        e
        for i, e in enumerate(holed.edges())
        if holed.edge_props(i).type == "line"
        and holed.edge_props(i).convex
        and holed.edge_props(i).dir == (0.0, 0.0, 1.0)
    ]
    b3d = holed.b3d()
    picked = [e for e in b3d.edges() if any(e.wrapped.IsSame(v) for v in vertical)]
    rounded = fillet(picked, fillet_mm)
    return holed.derive(rounded, rounded._history, feature="round", roles=blend_roles)
