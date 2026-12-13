"""measure.mass acceptance (ARCHITECTURE.md 8.9): cube, cylinder (B-rep and polygon-exact mesh), the bracket in
al6061, a two-material assembly (parallel-axis theorem), conventions and errors."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.measure import mass as _mass
from cad_for_ai.testing import approx, call, envelope, fixture_model, polygon, profile


def test_cube_mass_and_inertia() -> None:
    """10 mm cube, PLA 1.24 g/cm3: m = 1000 mm3 x 1.24e-3 g/mm3 = 1.240 g; about its centre
    Ixx = m (a^2 + a^2) / 12 = 1.24 x 200 / 12 = 20.667 g mm2; all three moments equal (degenerate), axes = world.
    Mesh (polygon-exact) and B-rep (BRepGProp) agree to the declared rel 1e-9."""
    for kernel in ("mesh", "brep"):
        res = call("measure.mass", model=f"fixture:cube:kernel={kernel}", material="material:pla")
        assert res.data["mass_g"] == approx(1.24)
        assert res.data["volume_mm3"] == approx(1000.0)
        assert res.data["com_mm"] == approx([0.0, 0.0, 5.0], abs=1e-9)
        assert res.data["inertia_com_g_mm2"][0][0] == approx(1.24 * 200 / 12)
        assert res.data["principal_g_mm2"] == approx([1.24 * 200 / 12] * 3)
        assert res.data["degenerate"] == [[0, 1], [0, 2], [1, 2]]
        assert np.allclose(res.data["principal_axes"], np.eye(3))
        assert res.method == ("exact_mesh" if kernel == "mesh" else "exact_brep")
    env = envelope("measure.mass", model="fixture:cube", material="material:pla")
    assert env["summary"].startswith("mass 1.24 g (pla 1.24 g/cm3)")


@pytest.mark.brep
def test_cylinder_brep_pla() -> None:
    """Cylinder r 5, h 20, PLA: V = 500 pi = 1570.796 mm3, m = 1.24e-3 V = 1.9478 g; Izz = m r^2 / 2 = 24.347,
    Ixx = Iyy = m (3 r^2 + h^2) / 12 = 77.100 g mm2 (ascending: 24.347, 77.100, 77.100; x and y degenerate)."""
    res = call("measure.mass", model="fixture:cylinder:kernel=brep", material="material:pla")
    m = 1.24e-3 * 500 * math.pi
    assert res.data["mass_g"] == approx(m) and round(res.data["mass_g"], 4) == 1.9478
    assert res.data["principal_g_mm2"] == approx([m * 12.5, m * 475 / 12, m * 475 / 12])
    assert round(res.data["principal_g_mm2"][0], 3) == 24.347 and round(res.data["principal_g_mm2"][1], 3) == 77.100
    assert res.data["degenerate"] == [[1, 2]]
    assert res.data["principal_axes"][0] == approx([0.0, 0.0, 1.0], abs=1e-12)
    assert res.data["gyration_mm"][0] == approx(math.sqrt(12.5))


def test_cylinder_mesh_polygon_exact() -> None:
    """The mesh cylinder is the regular n-gon prism (n from the sagitta rule): A = n/2 r^2 sin(2 pi/n), V = A h;
    a regular n-gon's polar moment about its centre is J = n r^4 / 12 sin(2 pi / n) (2 + cos(2 pi / n)) and is
    isotropic, so with rho = 1.24e-3: Izz = rho h J, Ixx = rho (h J / 2 + A h^3 / 12)."""
    model, exact = fixture_model("cylinder")
    n, r, h, rho = int(exact["segments"]), 5.0, 20.0, 1.24e-3
    area = polygon(n).area_mm2(r)
    j = n * r**4 / 12 * math.sin(2 * math.pi / n) * (2 + math.cos(2 * math.pi / n))
    res = call("measure.mass", model=model, material="material:pla")
    assert res.data["volume_mm3"] == approx(area * h)
    assert res.data["inertia_com_g_mm2"][2][2] == approx(rho * h * j)
    assert res.data["inertia_com_g_mm2"][0][0] == approx(rho * (h * j / 2 + area * h**3 / 12))
    assert res.data["inertia_com_g_mm2"][1][1] == approx(res.data["inertia_com_g_mm2"][0][0])


def _bracket_tensor_closed_form(rho: float) -> tuple[float, np.ndarray, np.ndarray]:
    """(mass, com, inertia about the com) of the bracket by superposition: the 60 x 40 x 8 plate on z = 0, minus the
    d10 through hole at (15, 0), minus four spandrels (a 2 x 2 corner square minus a quarter disc r 2 centred 2 mm
    in from each corner). Each piece is an extrusion of a planar region with area A, first moments (Sx, Sy) and
    second moments (Sxx, Syy, Sxy) about the origin: int x^2 dV = h Sxx, int z^2 dV = A h^3 / 3, int x z = Sx h^2 / 2."""
    h = 8.0
    pieces = []  # (sign, A, Sx, Sy, Sxx, Syy, Sxy)
    # plate [-30, 30] x [-20, 20]
    pieces.append((1, 2400.0, 0.0, 0.0, 40 * 60**3 / 12, 60 * 40**3 / 12, 0.0))
    # hole: disc r 5 at (15, 0)
    a = 25 * math.pi
    pieces.append((-1, a, 15 * a, 0.0, math.pi * 5**4 / 4 + a * 225, math.pi * 5**4 / 4, 0.0))
    r = 2.0
    q = math.pi * r * r / 4  # quarter disc area
    m1 = r**3 / 3  # first moment of the quarter disc about its centre, each axis
    q2 = math.pi * r**4 / 16  # second moment about its centre, each axis
    qxy = r**4 / 8  # product about its centre
    for sx in (-1, 1):
        for sy in (-1, 1):
            cx, cy = sx * 28.0, sy * 18.0  # centre of the fillet arc
            # corner square [28, 30] x [18, 20] (mirrored): centre (sx 29, sy 19)
            sq = (
                4.0,
                4 * sx * 29.0,
                4 * sy * 19.0,
                4 * (29.0**2 + 4 / 12),
                4 * (19.0**2 + 4 / 12),
                4 * sx * sy * 29 * 19,
            )
            # quarter disc toward the corner: local first moments (sx m1, sy m1), product sx sy qxy
            qd = (
                q,
                q * cx + sx * m1,
                q * cy + sy * m1,
                q2 + 2 * cx * sx * m1 + q * cx * cx,
                q2 + 2 * cy * sy * m1 + q * cy * cy,
                sx * sy * qxy + cx * sy * m1 + cy * sx * m1 + q * cx * cy,
            )
            pieces.append((-1, *sq))
            pieces.append((1, *qd))
    vol = sum(piece[0] * piece[1] for piece in pieces) * h
    first = np.zeros(3)
    second = np.zeros((3, 3))
    for s, area_, sx_, sy_, sxx, syy, sxy in pieces:
        first += s * np.array([sx_ * h, sy_ * h, area_ * h * h / 2])
        second += s * np.array(
            [
                [sxx * h, sxy * h, sx_ * h * h / 2],
                [sxy * h, syy * h, sy_ * h * h / 2],
                [sx_ * h * h / 2, sy_ * h * h / 2, area_ * h**3 / 3],
            ]
        )
    com = first / vol
    central = second - vol * np.outer(com, com)
    tensor = (np.trace(central) * np.eye(3) - central) * rho * 1e-3
    return vol * rho * 1e-3, com, tensor


@pytest.mark.brep
def test_bracket_al6061() -> None:
    """fixture:bracket in al6061 (2.7 g/cm3): V = 19072 - 168 pi, m = 2.7e-3 V = 50.0694 g, com x = -3000 pi / V =
    -0.508233, com (x, 0, 4); principal moments (7140.07, 15349.01, 21955.0) g mm2 as computed with OCP in the dev
    environment (8.9), and equal to the closed-form superposition of plate, hole and corner spandrels."""
    res = call("measure.mass", model="fixture:bracket", material="material:al6061")
    v = 19072 - 168 * math.pi
    assert res.data["mass_g"] == approx(2.7e-3 * v)
    assert round(res.data["mass_g"], 4) == 50.0694
    assert res.data["com_mm"] == approx([-3000 * math.pi / v, 0.0, 4.0], abs=1e-9)
    assert res.data["principal_g_mm2"] == approx([7140.07, 15349.01, 21955.0], abs=0.006)
    m, com, tensor = _bracket_tensor_closed_form(2.7)
    assert m == approx(res.data["mass_g"], rel=1e-12)
    assert np.allclose(com, res.data["com_mm"], atol=1e-9)
    assert np.allclose(np.linalg.eigvalsh(tensor), res.data["principal_g_mm2"], rtol=1e-9)
    assert np.allclose(res.data["principal_axes"], np.eye(3), atol=1e-12)
    assert "degenerate" not in res.data


def _two_cube_asm(d1: str, d3: str):
    from cad_for_ai.kernel.asm import AsmModel, PartRef
    from cad_for_ai.kernel.fixtures import get_fixture

    a, _ = get_fixture("cube")  # x, y in [-5, 5], z in [0, 10]
    b, _ = get_fixture("cube")
    to_a = np.eye(4)
    to_a[:3, 3] = [5.0, 5.0, 0.0]  # cube a at x 0..10
    to_b = np.eye(4)
    to_b[:3, 3] = [15.0, 5.0, 0.0]  # cube b at x 10..20
    parts = {
        "a": PartRef(hash=a.version_hash(), source="a@v1", material=d1),
        "b": PartRef(hash=b.version_hash(), source="b@v1", material=d3),
    }
    return AsmModel(parts=parts, placements={"a": to_a, "b": to_b}).with_parts({"a": a, "b": b})


def test_two_cube_assembly_parallel_axis() -> None:
    """Two 10 mm cubes side by side (x 0..10 at 1 g/cm3, 10..20 at 3 g/cm3): m = 1 + 3 = 4.000 g, com x =
    (1 x 5 + 3 x 15) / 4 = 12.500; about the com Ixx = 4 x 200 / 12 = 66.667 (y, z offsets 0) and
    Iyy = 66.667 + 1 x 7.5^2 + 3 x 2.5^2 = 141.667 g mm2 (parallel-axis theorem); parts lists both masses."""
    with (
        profile("material", "test_d1", {"density_g_cm3": 1.0}) as d1,
        profile("material", "test_d3", {"density_g_cm3": 3.0}) as d3,
    ):
        res = call("measure.mass", model=_two_cube_asm(d1, d3))
    assert res.data["mass_g"] == approx(4.0)
    assert res.data["com_mm"] == approx([12.5, 5.0, 5.0])
    assert res.data["inertia_com_g_mm2"][0][0] == approx(800 / 12)
    assert res.data["inertia_com_g_mm2"][1][1] == approx(800 / 12 + 56.25 + 18.75)
    assert round(res.data["inertia_com_g_mm2"][1][1], 3) == 141.667
    assert res.data["density_g_cm3"] == approx(2.0)
    rows = {r[0]: r for r in res.data["parts"]["rows"]}
    assert rows["a"][1:] == ["material:test_d1", approx(1.0)] and rows["b"][2] == approx(3.0)


def test_density_exclusive_and_errors() -> None:
    """density_g_cm3 replaces the material (7.85 x 6 = 47.1 g for the 10 x 20 x 30 box); passing both is
    E_PARAM_CONFLICT; an open surface has no volume (E_KERNEL_MISMATCH)."""
    res = call("measure.mass", model="fixture:box", density_g_cm3=7.85)
    assert res.data["mass_g"] == approx(47.1) and res.data["density_g_cm3"] == approx(7.85)
    with pytest.raises(CadError) as info:
        call("measure.mass", model="fixture:box", density_g_cm3=7.85, material="material:pla")
    assert info.value.code == "E_PARAM_CONFLICT"
    with pytest.raises(CadError) as info:
        call("measure.mass", model="fixture:box", density_g_cm3="7.85 g/mm3")
    assert info.value.code in ("E_UNIT_DIMENSION", "E_UNIT_UNKNOWN")
    from cad_for_ai.core.ctx import Ctx

    with pytest.raises(CadError) as info:
        _mass.mass(Ctx(op="measure.mass"), model="fixture:cube", material=None, density_g_cm3=None, pose={})
    assert info.value.code == "E_PARAM_MISSING" and info.value.retry == {"material": "material:pla"}


def test_default_material_comes_from_settings() -> None:
    """Without material or density the runtime fills material from settings.defaults (material:pla unless
    configured): the 10 mm cube weighs 1000 x 1.24e-3 = 1.24 g. Only a call that bypasses the runtime (above) can
    reach E_PARAM_MISSING."""
    res = call("measure.mass", model="fixture:cube")
    assert res.data["mass_g"] == approx(1.24) and res.data["density_g_cm3"] == approx(1.24)
    assert envelope("measure.mass", model="fixture:cube")["summary"].startswith("mass 1.24 g (pla")


@pytest.mark.brep
def test_open_and_inside_out_breps_are_invalid() -> None:
    """Only closed, outward solids have mass: a 10 mm box shell without its top encloses nothing (integrating it
    gave 0.8 g with a centre of mass below the part) and a box whose faces were reversed integrates to -1000 mm3;
    both are E_MODEL_INVALID (param model), as in measure.volume. The same box closed and outward: 1.24 g."""
    from build123d import Box, Shell

    from cad_for_ai.kernel.brep import BrepModel

    box = Box(10, 10, 10)
    shell = BrepModel.from_shape(Shell([f for f in box.faces() if f.normal_at().Z < 0.5]), feature="tray")
    flipped = BrepModel.from_shape(box.wrapped.Reversed(), feature="box")
    for model in (shell, flipped):
        for op in ("measure.mass", "measure.volume"):
            with pytest.raises(CadError) as info:
                call(op, model=model)
            assert info.value.code == "E_MODEL_INVALID" and info.value.param == "model"
    assert call("measure.mass", model=BrepModel.from_shape(box, feature="box")).data["mass_g"] == approx(1.24)


@pytest.mark.brep
def test_degenerate_within_declared_accuracy() -> None:
    """The tessellation of the B-rep sphere r 10 (0.01 mm, 2 deg; method tess, rel 4 (1 - cos 2 deg) = 2.4e-3)
    has principal moments equal within 4e-5 of each other, far inside its declared band: all three pairs are
    degenerate and the axes are the world axes, as on the B-rep itself, instead of a permutation set by noise."""
    from cad_for_ai.kernel.convert import to_mesh

    brep = fixture_model("sphere", kernel="brep")[0]
    for model in (brep, to_mesh(brep, tol_mm=0.01, angle_deg=2.0)):
        res = call("measure.mass", model=model, density_g_cm3=1.0)
        assert res.data["degenerate"] == [[0, 1], [0, 2], [1, 2]]
        assert np.allclose(res.data["principal_axes"], np.eye(3))


def test_units_assumed_warns_on_every_measurement() -> None:
    """A model whose units were assumed on import (meta units_source "assumed") warns W_UNITS_ASSUMED once, in
    measure.mass and measure.volume too (section 4.6: "mass 12.4 g (units assumed)"); a native model does not."""
    model = fixture_model("cube")[0]
    assumed = model.evolve(meta={**dict(model.meta), "units_source": "assumed"})
    for op, extra in (("measure.mass", {"material": "material:pla"}), ("measure.volume", {}), ("measure.summary", {})):
        env = envelope(op, model=assumed, **extra)
        assert [w["code"] for w in env.get("warn", [])].count("W_UNITS_ASSUMED") == 1, (op, env.get("warn"))
        assert "units assumed" in env["summary"]
        assert "W_UNITS_ASSUMED" not in [w["code"] for w in envelope(op, model=model, **extra).get("warn", [])]
