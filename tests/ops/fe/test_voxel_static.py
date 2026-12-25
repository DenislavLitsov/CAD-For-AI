"""fe.voxel_static acceptance (section 8.14): closed-form benchmarks in model mode (axial bar, cantilever, stress
concentration of a central hole, of edge notches and of a pressurised thick tube over a refinement series), printed
mode on synthetic beads with gcode.voxelize stubbed, equilibrium, disconnected and fused bodies, the DOF cap, errors,
the trust metadata (accuracy from the resolution, singular places, point loads) and the safety-factor check with its
negative control.

Test material "material:fe_test": E 2000 MPa, nu 0.3, yield 50 MPa, uts 60 MPa, fdm e_z_ratio 0.75,
e_across_ratio 0.9, bond_strength_ratio 0.5, uncertainty_ratio 0.3."""

from __future__ import annotations

import math
import time
import tracemalloc
from collections.abc import Iterator

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.api import save
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result, derive_verdict
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.model import Intent
from cad_for_ai.kernel.toolpath import ToolpathModel
from cad_for_ai.lib.fe.grid import estimate_dofs
from cad_for_ai.ops.fe import voxel_static as _voxel_static  # noqa: F401 - registers fe.voxel_static
from cad_for_ai.testing import call, envelope, fixture_model, profile, stub_op

E, NU = 2000.0, 0.3
EZ, EA = 0.75, 0.9
MATERIAL = {
    "density_g_cm3": 1.0,
    "e_mpa": E,
    "poisson_ratio": NU,
    "yield_mpa": 50.0,
    "uts_mpa": 60.0,
    "fdm": {"e_z_ratio": EZ, "e_across_ratio": EA, "bond_strength_ratio": 0.5},
    "uncertainty_ratio": 0.3,
}
BEAM = "fixture:box:x_mm=100,y_mm=10,z_mm=10"


@pytest.fixture
def mat() -> Iterator[str]:
    with profile("material", "fe_test", MATERIAL) as ref:
        yield ref


def _rollers(mesh: MeshModel, top: str = "box.bottom") -> MeshModel:
    """Symmetry rollers: z held on the bottom, x on side[-x], y on side[-y] (free lateral contraction)."""
    return mesh.evolve(
        intents=(
            Intent("hold_z", "fixture", (top,), {"dofs": "z"}),
            Intent("hold_x", "fixture", ("box.side[-x]",), {"dofs": "x"}),
            Intent("hold_y", "fixture", ("box.side[-y]",), {"dofs": "y"}),
        )
    )


# -- model mode: closed forms ----------------------------------------------------------------------------------------


def test_axial_bar(mat: str) -> None:
    """Bar 10 x 10 x 40 on symmetry rollers (bottom z, side[-x] x, side[-y] y: free lateral contraction), 100 N on
    the top: uniform uniaxial stress, so the stiffness |F|^2 / (f . u) = E A / L = 2000 x 100 / 40 = 5000 N/mm within
    1e-6 (CG at rtol 1e-8), the top moves F L / (E A) = 0.02 mm and the reactions balance to < 1e-6."""
    bar, _ = fixture_model("box", x_mm=10, y_mm=10, z_mm=40)
    res = call(
        "fe.voxel_static",
        model=_rollers(bar),
        material=mat,
        voxel_mm=1.0,
        loads=[{"at": "box.top", "force_n": [0, 0, 100]}],
    )
    assert res.data["iterations"] > 0  # the CG path
    assert res.data["stiffness_n_per_mm"] == pytest.approx(5000.0, rel=1e-6)
    fem, u = res.raw["fem"], res.raw["u"]
    top = np.flatnonzero(np.abs(fem.node_xyz[:, 2] - 40.0) < 1e-9)
    assert u[3 * top + 2] == pytest.approx(np.full(len(top), 0.02), rel=1e-6)
    assert res.data["reaction_balance_ratio"] < 1e-6


def test_two_grid_comparison_keeps_fine_field(mat, ws):
    bar, _ = fixture_model("box", x_mm=8, y_mm=8, z_mm=16)
    ref = save(_rollers(bar), "bar")
    result = call(
        "fe.voxel_static",
        model=ref,
        material=mat,
        voxel_mm=1,
        compare_voxel_mm=2,
        grid_tolerance_ratio=0.005,
        loads=[{"at": "box.top", "force_n": [0, 0, 64]}],
    )
    data = result.data
    assert data["grid_within_tolerance"] and data["converged"]
    assert data["comparison_voxel_mm"] == 2 and data["voxel_mm"] == 1
    assert data["elements"] == 8 * 8 * 16 and data["comparison_dofs"] == 5 * 5 * 9 * 3
    # Uniform uniaxial tension with rollers. sigma = 1 MPa, axial tip
    # displacement = 0.008 mm, work = 1/2 x 64 x 0.008 N mm.
    rows = {row[0]: row[1:] for row in data["grid_comparison"]["rows"]}
    assert rows["strain_energy_nmm"][:2] == pytest.approx([0.256, 0.256], rel=1e-6)
    assert rows["max_von_mises_mpa"][:2] == pytest.approx([1, 1], rel=1e-6)
    assert result.raw["fem"].dofs == data["dofs"] == 9 * 9 * 17 * 3
    assert data["max_grid_change_ratio"] < 1e-5
    path = ws.root / result.files["field"]
    with np.load(path, allow_pickle=False) as archive:
        assert archive["u_mm"].size == data["dofs"]
        assert len(archive["conn"]) == data["elements"]
    assert len(list(path.parent.glob("*.npz"))) == 1


def test_grid_change_is_separate_from_solver_convergence(mat):
    params = {
        "model": BEAM,
        "material": mat,
        "fixtures": ["box.side[-x]"],
        "loads": [{"at": "box.side[+x]", "force_n": [0, 0, -10]}],
    }
    results = [call("fe.voxel_static", **params, voxel_mm=v) for v in (5, 2.5)]
    trial = call("fe.voxel_static", **params, voxel_mm=2.5, compare_voxel_mm=5, grid_tolerance_ratio=0.0001)
    assert trial.data["converged"] and not trial.data["grid_within_tolerance"]
    assert trial.verdict == "incomplete"
    assert trial.data["comparison_verdict"] == results[0].verdict
    for metric, a, b, relative in trial.data["grid_comparison"]["rows"]:
        assert [a, b] == pytest.approx([r.data[metric] for r in results], rel=1e-6)
        assert relative == pytest.approx(1 - min(a, b) / max(a, b))
    # Failure at the primary resolution remains a failure.
    over = call(
        "fe.voxel_static",
        **(params | {"loads": [{"at": "box.side[+x]", "force_n": [0, 0, -500]}]}),
        voxel_mm=2.5,
        compare_voxel_mm=5,
        grid_tolerance_ratio=0,
    )
    assert over.verdict == "fail"


@pytest.mark.parametrize(
    "params",
    [
        {"compare_voxel_mm": 2},
        {"voxel_mm": 1, "compare_voxel_mm": 1},
        {"voxel_mm": 1, "compare_voxel_mm": 0.5},
        {"grid_tolerance_ratio": 0.1},
        {"voxel_mm": 1, "compare_voxel_mm": 2, "grid_tolerance_ratio": 2},
    ],
)
def test_invalid_grid_comparison(params):
    with pytest.raises(CadError) as fault:
        call("fe.voxel_static", model=BEAM, **params)
    assert fault.value.code in {"E_PARAM_RANGE", "E_PARAM_MISSING"}


def test_cantilever(mat: str) -> None:
    """Cantilever L100 b10 h10, E 2000, 10 N at the tip, 4 voxels through the thickness (voxel 2.5 mm): tip
    deflection F L^3 / (3 E I) = 10 x 100^3 / (3 x 2000 x 833.33) = 2.0 mm within 3 % (accuracy.rel); at mid-span
    (50 mm from the fixed face) the top and bottom fibres carry M c / I = 500 x 5 / 833.33 = +-3.0 MPa within 5 %."""
    res = call(
        "fe.voxel_static",
        model=BEAM,
        material=mat,
        voxel_mm=2.5,
        fixtures=["box.side[-x]"],
        loads=[{"at": "box.side[+x]", "force_n": [0, 0, -10]}],
    )
    assert res.accuracy["rel"] == 0.03
    fem, u = res.raw["fem"], res.raw["u"]
    x = fem.node_xyz
    tip = np.flatnonzero(np.abs(x[:, 0] - 50.0) < 1e-9)
    assert -u[3 * tip + 2].mean() == pytest.approx(2.0, rel=0.03)
    assert res.data["max_disp_mm"] == pytest.approx(2.0, rel=0.03)
    assert res.data["stiffness_n_per_mm"] == pytest.approx(5.0, rel=0.03)
    sig = res.raw["sigma_nodes"]
    mid = np.abs(x[:, 0]) < 1e-9
    top = np.flatnonzero(mid & (np.abs(x[:, 2] - 10.0) < 1e-9))
    bottom = np.flatnonzero(mid & (np.abs(x[:, 2]) < 1e-9))
    assert sig[top, 0].mean() == pytest.approx(3.0, rel=0.05)
    assert sig[bottom, 0].mean() == pytest.approx(-3.0, rel=0.05)


def _plate_hole(length: float, width: float, t: float, d: float, segments: int = 256) -> MeshModel:
    box = MeshModel.from_manifold(
        m3d.Manifold.cube((length, width, t), center=True), feature="plate", roles_by_normal=True
    )
    pin = MeshModel.from_manifold(
        m3d.Manifold.cylinder(4 * t, d / 2, d / 2, segments, center=True), feature="hole", role="wall"
    )
    return box.boolean(pin, "cut", feature="cut1", expect_bodies=1)


def _plate_notches(length: float, width: float, t: float, r: float, segments: int = 256) -> MeshModel:
    box = MeshModel.from_manifold(
        m3d.Manifold.cube((length, width, t), center=True), feature="plate", roles_by_normal=True
    )
    c = m3d.Manifold.cylinder(4 * t, r, r, segments, center=True)
    cutter = MeshModel.from_manifold(
        c.translate((0, width / 2, 0)) + c.translate((0, -width / 2, 0)), feature="notch", role="wall"
    )
    return box.boolean(cutter, "cut", feature="cut1", expect_bodies=1)


@pytest.mark.parametrize(
    ("voxel_mm", "t_mm", "band"),
    [(1.25, 2.5, 0.25), (1.0, 2.0, 0.25), (0.625, 2.5, 0.15), (0.5, 2.0, 0.15), (0.3125, 0.625, 0.15)],
)
def test_kt_hole(mat: str, voxel_mm: float, t_mm: float, band: float) -> None:
    """Plate 60 x 40 x t with a central d10 hole, clamped at one end, 100 N tension at the other. Heywood: peak /
    net-section stress F / ((w - d) t) = 2 + (1 - d/w)^3 = 2.4219, within 15 % at >= 8 voxels per hole radius and
    25 % at 4..8. The voxels divide t, so the solved plate is the stated one: the 2 mm plate of 8.14 at 5 and 10
    voxels per radius, 2.5 mm at exactly 4 and 8, two voxels thick at 16 (the patch peak converges where the largest
    nodal stress read +20 %). accuracy.stress_rel follows the bands and the hotspot is the hole wall."""
    plate = _plate_hole(60.0, 40.0, t_mm, 10.0)
    res = call(
        "fe.voxel_static",
        model=plate,
        material=mat,
        voxel_mm=voxel_mm,
        fixtures=["plate.side[-x]"],
        loads=[{"at": "plate.side[+x]", "force_n": [100, 0, 0]}],
    )
    kt = res.data["max_von_mises_mpa"] / (100.0 / ((40.0 - 10.0) * t_mm))
    assert kt == pytest.approx(2.0 + (1 - 10.0 / 40.0) ** 3, rel=band)
    assert res.accuracy["stress_rel"] == band
    assert res.findings[0].ref == "hole.wall"


@pytest.mark.parametrize(
    ("voxel_mm", "band"), [(0.5, 0.25), (0.25, 0.15), pytest.param(0.125, 0.15, marks=pytest.mark.slow)]
)
def test_kt_semicircular_edge_notches(mat: str, voxel_mm: float, band: float) -> None:
    """Strip 30 x 20, two voxels thick (t = 2 v, solved exactly), with semicircular edge notches r = 2 = width / 10 on
    both edges, 100 N tension: peak / remote (gross-section F / (20 t)) stress = 3.065 (semicircular edge notch in a
    wide plate; Peterson's finite-width formula gives 3.02 for 2r/W = 0.2, inside the band) within 15 % at 8 and 16
    voxels per radius and 25 % at 4; stress_rel follows the bands."""
    t = 2 * voxel_mm
    plate = _plate_notches(30.0, 20.0, t, 2.0)
    res = call(
        "fe.voxel_static",
        model=plate,
        material=mat,
        voxel_mm=voxel_mm,
        fixtures=["plate.side[-x]"],
        loads=[{"at": "plate.side[+x]", "force_n": [100, 0, 0]}],
    )
    kt = res.data["max_von_mises_mpa"] / (100.0 / (20.0 * t))
    assert kt == pytest.approx(3.065, rel=band)
    assert res.accuracy["stress_rel"] == band
    assert res.findings[0].ref == "notch.wall"


@pytest.mark.parametrize(("voxel_mm", "band"), [(2.5, 0.25), (1.25, 0.15), (0.625, 0.15), (0.3125, 0.15)])
def test_lame_tube_peak_converges(mat: str, voxel_mm: float, band: float) -> None:
    """Thick tube ri 10, ro 20 (4 voxels high: sigma_z = 0, so the open-ended Lame solution is exact in 3D) under
    10 MPa internal pressure, on rollers (z on the bottom, x and y at points of the outer rim, where the radial
    growth moves them along the other axis only). Lame at the inner wall: sigma_t = p (ro^2 + ri^2) / (ro^2 - ri^2)
    = 16.667, sigma_r = -10, von Mises sqrt(st^2 + sr^2 - st sr) = 23.333 MPa, within the bands at 4, 8, 16 and 32
    voxels per radius (the largest nodal stress read +26 % at 16 and kept growing)."""
    tube, _ = fixture_model("tube", od_mm=40, id_mm=20, h_mm=4 * voxel_mm)
    fixtures = [
        {"at": "tube.bottom", "dofs": "z"},
        {"at": "point(0,-20,0)", "dofs": "x"},
        {"at": "point(0,20,0)", "dofs": "x"},
        {"at": "point(-20,0,0)", "dofs": "y"},
    ]
    res = call(
        "fe.voxel_static",
        model=tube,
        material=mat,
        voxel_mm=voxel_mm,
        fixtures=fixtures,
        loads=[{"at": "tube.inner", "pressure_mpa": 10.0}],
    )
    k = (20.0**2 + 10.0**2) / (20.0**2 - 10.0**2)
    lame = math.sqrt((10 * k) ** 2 + 10.0**2 + 10 * k * 10.0)
    assert lame == pytest.approx(23.3333, rel=1e-4)
    assert res.data["max_von_mises_mpa"] == pytest.approx(lame, rel=band)
    assert res.accuracy["stress_rel"] == band and res.findings[0].ref == "tube.inner"


def test_low_resolution_warns_and_widens_the_band(mat: str) -> None:
    """A 60 x 40 x 5 plate with a d10 hole at voxel 2.0 mm: the hole spans 2.5 voxels per radius (< 4), so
    W_LOW_RESOLUTION names the hotspot radius and stress_rel is 0.5; at voxel 1.25 (4 voxels per radius, 4 voxels
    through the 5 mm plate, which the voxel divides) nothing warns about resolution (negative control)."""
    plate = _plate_hole(60.0, 40.0, 5.0, 10.0)
    args = {"fixtures": ["plate.side[-x]"], "loads": [{"at": "plate.side[+x]", "force_n": [100, 0, 0]}]}
    low = envelope("fe.voxel_static", model=plate, material=mat, voxel_mm=2.0, **args)
    msgs = [w["msg"] for w in low.get("warn", []) if w["code"] == "W_LOW_RESOLUTION"]
    assert any("hotspot radius" in m for m in msgs)
    assert low["accuracy"]["stress_rel"] == 0.5
    ok = envelope("fe.voxel_static", model=plate, material=mat, voxel_mm=1.25, **args)
    assert "W_LOW_RESOLUTION" not in [w["code"] for w in ok.get("warn", [])]
    assert ok["accuracy"]["stress_rel"] == 0.25 and ok["accuracy"]["rel"] == 0.03


def test_a_hole_of_a_few_voxels_is_no_sharp_corner(mat: str) -> None:
    """A 3.2 mm hole at voxel 2 mm: the peak is as uncertain as in a corner (stress_rel 0.5), but finer voxels help. The
    reply names the radius instead of calling the round wall a sharp inner corner."""
    env = envelope(
        "fe.voxel_static",
        model=_plate_hole(60.0, 40.0, 12.0, 3.2),
        material=mat,
        voxel_mm=2.0,
        fixtures=["plate.side[-x]"],
        loads=[{"at": "plate.side[+x]", "force_n": [1000, 0, 0]}],
    )
    assert env["accuracy"]["stress_rel"] == 0.5
    (msg,) = [w["msg"] for w in env["warn"] if w["code"] == "W_LOW_RESOLUTION"]
    assert "hotspot radius 1.6 mm spans 0.8 voxels" in msg and "corner" not in msg
    assert "corner" not in env["findings"]["top"][0]["hint"]


def test_a_small_fillet_counts_beside_a_wide_round_face(mat: str) -> None:
    """A post of 40 mm with a fillet of 1 mm at its foot. The voxels at the peak belong to the wall of the post, whose
    radius spans 10 voxels, but the stress goes with the fillet, which spans half of one."""
    turn = np.linspace(0, math.pi / 2, 24)
    fillet = [(21 - math.sin(t), 11 - math.cos(t)) for t in turn]
    outline = [(0, 0), (32, 0), (32, 10), *fillet, (20, 34), (0, 34)]
    post = MeshModel.from_manifold(m3d.CrossSection([outline]).revolve(128), feature="post", roles_by_normal=True)
    env = envelope(
        "fe.voxel_static",
        model=post,
        material=mat,
        voxel_mm=2.0,
        fixtures=["post.bottom"],
        loads=[{"at": "faces(max=z)", "force_n": [3000, 0, 0]}],
    )
    assert env["accuracy"]["stress_rel"] == 0.5 and env["verdict"] == "warn"
    (msg,) = [w["msg"] for w in env["warn"] if "hotspot" in w["msg"]]
    assert "hotspot radius 1 mm spans 0.5 voxels" in msg and "corner" not in msg


@pytest.mark.brep
def test_a_ball_shaped_pit_keeps_its_radius(mat: str) -> None:
    """A pit of 6 mm spans 7.5 voxels. Some facets of an exact ball are narrow and askew, but they do not make a tight
    hollow of it."""
    block = call("part.primitive", shape="box", size_mm=[50, 40, 20], feature="block").models["out"]
    ball = call("part.primitive", shape="sphere", r_mm=6, feature="ball").models["out"]
    top = block.bbox()[1][2] - sum(z for _, _, z in ball.bbox()) / 2
    ball = call("model.transform", model=ball, translate_mm=[0, 0, top]).models["out"]
    pit = call("part.boolean", a=block, b=ball, op="cut").models["out"]
    load = [{"at": "block.side[+x]", "force_n": [8000, 0, 0]}]
    env = envelope("fe.voxel_static", model=pit, material=mat, voxel_mm=0.8, fixtures=["block.side[-x]"], loads=load)
    assert env["accuracy"]["stress_rel"] == 0.25 and env["findings"]["top"][0]["sev"] == "info"
    assert "hotspot radius" not in " ".join(w["msg"] for w in env["warn"])


@pytest.mark.brep
def test_an_exact_solid_with_a_small_hole_needs_little_memory(mat: str) -> None:
    """The narrow facets of an exact round face lie so close together that a list of all their pairs took 38 GB."""
    block = call("part.primitive", shape="box", size_mm=[50, 40, 20], feature="block").models["out"]
    drilled = call("part.hole", model=block, face="block.top", at_mm=[[0, 0]], diameter_mm=3).models["out"]
    load = [{"at": "block.side[+x]", "force_n": [100, 0, 0]}]
    tracemalloc.start()
    try:
        env = envelope("fe.voxel_static", model=drilled, material=mat, fixtures=["block.side[-x]"], loads=load)
        assert env["ok"] and tracemalloc.get_traced_memory()[1] < 1e9
    finally:
        tracemalloc.stop()


def test_reactions_balance(mat: str) -> None:
    """Cantilever on the CG path (voxel 1.25 mm, 19683 DOFs): |sum R + sum F| / |sum F| < 1e-6, also recomputed
    from the returned reactions."""
    res = call(
        "fe.voxel_static",
        model=BEAM,
        material=mat,
        voxel_mm=1.25,
        fixtures=["box.side[-x]"],
        loads=[{"at": "box.side[+x]", "force_n": [0, 3, -10]}],
    )
    assert res.data["iterations"] > 0 and res.data["converged"] is True
    assert res.data["reaction_balance_ratio"] < 1e-6
    total = res.raw["reactions"].reshape(-1, 3).sum(axis=0) + res.raw["f"].reshape(-1, 3).sum(axis=0)
    assert np.linalg.norm(total) / math.hypot(3, 10) < 1e-6


@pytest.mark.parametrize("imbalance", [0.0, 1e-9, 1e-6, 1e-4])
def test_couple_and_nearly_opposed_loads(mat: str, imbalance: float) -> None:
    """Opposing x forces on faces 10 mm apart retain a 100 N mm moment at zero net force."""
    result = call(
        "fe.voxel_static",
        model=BEAM,
        material=mat,
        voxel_mm=2.5,
        fixtures=["box.side[-x]"],
        loads=[
            {"at": "box.top", "force_n": [10, 0, 0]},
            {"at": "box.bottom", "force_n": [-10 + imbalance, 0, 0]},
        ],
    )
    data = result.data
    expected = 100 - 5 * imbalance
    assert data["balance_origin_mm"] == pytest.approx([0, 0, 5])
    assert data["applied_moment_nmm"] == pytest.approx([0, expected, 0], abs=1e-8)
    assert data["reaction_moment_nmm"] == pytest.approx([0, -expected, 0], abs=1e-6)
    assert data["applied_force_n"] == pytest.approx([imbalance, 0, 0], abs=1e-12)
    assert data["reaction_force_n"] == pytest.approx([-imbalance, 0, 0], abs=1e-7)
    assert data["force_scale_n"] == pytest.approx(20 - imbalance)
    assert data["moment_balance_ratio"] < 1e-6 and data["reaction_balance_ratio"] < 1e-6
    assert data["strain_energy_nmm"] > 0
    if imbalance == 0:
        assert data["stiffness_n_per_mm"] is None


def test_cantilever_grid_refinement_and_load_scaling(mat: str) -> None:
    """A 100 mm cantilever under 10 N has I=10^4/12 and beam deflection 2 mm at E=2000."""

    def bend(v: float, load: float):
        return call(
            "fe.voxel_static",
            model=BEAM,
            material=mat,
            voxel_mm=v,
            fixtures=["box.side[-x]"],
            loads=[{"at": "box.side[+x]", "force_n": [0, 0, -load]}],
        ).data

    meshes = [5, 2.5, 2, 1.25]
    results = [bend(v, 10) for v in meshes]
    for voxel, row in zip(meshes, results):
        assert row["voxel_mm"] == voxel and row["elements"] == round(10000 / voxel**3)
        assert row["balance_span_mm"] == pytest.approx(100)
        assert row["applied_moment_nmm"] == pytest.approx([0, 500, 0], abs=1e-7)
        assert row["reaction_moment_nmm"] == pytest.approx([0, -500, 0], abs=0.001)
        assert row["applied_force_n"] == pytest.approx([0, 0, -10], abs=1e-7)
        assert row["reaction_force_n"] == pytest.approx([0, 0, 10], abs=1e-5)
        assert row["strain_energy_nmm"] == pytest.approx(0.5 * 10 * 2, rel=0.03)
        assert row["max_disp_mm"] == pytest.approx(2, rel=0.03)
        assert row["reaction_balance_ratio"] < 1e-6 and row["moment_balance_ratio"] < 1e-6
    displacement = [r["max_disp_mm"] for r in results]
    assert abs(displacement[-1] - displacement[-2]) < abs(displacement[1] - displacement[0])
    assert abs(displacement[-1] - 2) < abs(displacement[0] - 2)
    scaled = bend(2.5, 20)
    for key, power in (
        ("max_disp_mm", 1),
        ("max_von_mises_mpa", 1),
        ("strain_energy_nmm", 2),
        ("stiffness_n_per_mm", 0),
    ):
        assert scaled[key] == pytest.approx(2**power * results[1][key], rel=1e-6)


def test_balanced_forces_cannot_hide_a_spurious_moment(mat: str, monkeypatch) -> None:
    from cad_for_ai.lib.fe import solve

    original = solve.reactions

    def wrong_moment(k, u, f, fixed):
        reaction = original(k, u, f, fixed)
        # A fictitious couple keeps the net support force unchanged.
        xyz = np.flatnonzero(fixed.reshape(-1, 3).all(axis=1))
        reaction[3 * xyz[0]] += 10
        reaction[3 * xyz[-1]] -= 10
        return reaction

    monkeypatch.setattr(solve, "reactions", wrong_moment)
    with pytest.raises(CadError) as err:
        call(
            "fe.voxel_static",
            model=BEAM,
            material=mat,
            voxel_mm=2.5,
            fixtures=["box.side[-x]"],
            loads=[{"at": "box.side[+x]", "force_n": [0, 0, -10]}],
        )
    assert err.value.code == "E_FE_EQUILIBRIUM" and "moment imbalance" in err.value.msg


@pytest.mark.parametrize("modulus,large", [(E, True), (10 * E, False)])
def test_safety_factor_does_not_round_across_a_limit(modulus: float, large: bool) -> None:
    def bend(force: float, mat: str):
        return call(
            "fe.voxel_static",
            model=BEAM,
            material=mat,
            voxel_mm=2.5,
            fixtures=["box.side[-x]"],
            loads=[{"at": "box.side[+x]", "force_n": [0, 0, -force]}],
        )

    with profile("material", "fe_limit", {**MATERIAL, "e_mpa": modulus}) as mat:
        # Same load and yield limit, but only the stiffer bar remains within
        # the small-displacement assumption close to the stress limit.
        limit = 10 * bend(10, mat).data["safety_factor"]
        for scale, check, severity in [(1 - 2e-7, "near", "warn"), (1 + 2e-7, "fail", "fail")]:
            result = bend(limit * scale, mat)
            assert (result.data["max_disp_ratio"] > 0.05) == large
            assert result.data["safety_factor"] == pytest.approx(1 / scale, abs=1e-8)
            assert result.checks[0].value == result.data["safety_factor"]
            assert result.checks[0].status == check and result.findings[0].sev == severity
            assert result.verdict == ("incomplete" if large and check == "near" else severity)


def test_safety_factor_check_and_its_negative_control(mat: str) -> None:
    """fe.safety_factor >= 1: 10 N on the cantilever (bending stress about 6 MPa near the support, yield 50) passes
    with SF about 9; 200 N (about 113 MPa) fails, with a failing FE_HOTSPOT flagged at the (singular) support. The
    check and the hotspot use one rule (near_policy fail): inside the band SF < 1 fails both ways (98 N, SF about
    0.9), SF > 1 is near and warns both ways (68 N, SF about 1.3)."""
    args = {"model": BEAM, "material": mat, "voxel_mm": 2.5, "fixtures": ["box.side[-x]"]}
    ok = call("fe.voxel_static", loads=[{"at": "box.side[+x]", "force_n": [0, 0, -10]}], **args)
    assert ok.checks[0].id == "fe.safety_factor" and ok.checks[0].status == "pass"
    assert ok.data["safety_factor"] == pytest.approx(1 / ok.data["utilisation_ratio"])
    bad = call("fe.voxel_static", loads=[{"at": "box.side[+x]", "force_n": [0, 0, -200]}], **args)
    assert bad.checks[0].status == "fail" and bad.data["safety_factor"] < 1.0
    assert bad.data["max_disp_ratio"] > 0.05 and bad.verdict == "fail"
    assert bad.findings[0].code == "FE_HOTSPOT" and bad.findings[0].sev == "fail"
    assert "support" in (bad.findings[0].hint or "") and bad.accuracy["stress_rel"] == 0.5
    below = call("fe.voxel_static", loads=[{"at": "box.side[+x]", "force_n": [0, 0, -98]}], **args)
    assert 0.8 < below.data["safety_factor"] < 1.0
    assert (below.checks[0].status, below.findings[0].sev) == ("fail", "fail")
    above = call("fe.voxel_static", loads=[{"at": "box.side[+x]", "force_n": [0, 0, -68]}], **args)
    assert 1.0 < above.data["safety_factor"] < 1.6
    assert (above.checks[0].status, above.findings[0].sev) == ("near", "warn")
    assert derive_verdict(above.checks, above.findings) == "warn"


# -- safety checks ---------------------------------------------------------------------------------------------------


def test_unfixed_body_raises_disconnected(mat: str) -> None:
    """fixture:two_boxes (two 10 mm cubes 0.5 mm apart): holding box_a and loading box_b raises E_FE_DISCONNECTED
    naming box_b; holding both bodies solves (negative control)."""
    with pytest.raises(CadError) as info:
        call(
            "fe.voxel_static",
            model="fixture:two_boxes",
            material=mat,
            voxel_mm=0.5,
            fixtures=["box_a.side[-x]"],
            loads=[{"at": "box_b.side[+x]", "force_n": [10, 0, 0]}],
        )
    assert info.value.code == "E_FE_DISCONNECTED"
    assert "box_b" in info.value.msg and info.value.candidates[0]["ref"].startswith("box_b")
    res = call(
        "fe.voxel_static",
        model="fixture:two_boxes",
        material=mat,
        voxel_mm=0.5,
        fixtures=["box_a.side[-x]", "box_b.bottom"],
        loads=[{"at": "box_b.side[+x]", "force_n": [10, 0, 0]}],
    )
    assert res.data["converged"] is True


def test_roller_alone_leaves_a_rigid_motion(mat: str) -> None:
    """A z roller on the bottom only lets the bar slide and spin in the plane: E_FE_DISCONNECTED (3/6 held)."""
    bar, _ = fixture_model("box", x_mm=10, y_mm=10, z_mm=40)
    model = bar.evolve(intents=(Intent("hold_z", "fixture", ("box.bottom",), {"dofs": "z"}),))
    with pytest.raises(CadError) as info:
        call(
            "fe.voxel_static", model=model, material=mat, voxel_mm=2.0, loads=[{"at": "box.top", "force_n": [0, 0, 1]}]
        )
    assert info.value.code == "E_FE_DISCONNECTED" and "3/6" in info.value.msg


def test_dof_cap_raises_too_large(mat: str) -> None:
    """voxel_mm 0.5 on the cantilever needs about 3 x 201 x 21 x 21 = 266k DOFs: with max_dofs 2000 it raises
    E_TOO_LARGE naming that cap with a coarser voxel to retry, and the retry fits (DOFs <= 2000); without voxel_mm
    the default voxel is coarsened to fit and snapped to a whole number of voxels through the 10 mm walls."""
    args = {"fixtures": ["box.side[-x]"], "loads": [{"at": "box.side[+x]", "force_n": [0, 0, -10]}]}
    with pytest.raises(CadError) as info:
        call("fe.voxel_static", model=BEAM, material=mat, voxel_mm=0.5, max_dofs=2000, **args)
    assert info.value.code == "E_TOO_LARGE" and info.value.param == "voxel_mm" and info.value.retry["voxel_mm"] > 0.5
    assert "max_dofs 2000 " in info.value.msg and "crop" not in (info.value.fix or "")
    retried = call("fe.voxel_static", model=BEAM, material=mat, max_dofs=2000, **info.value.retry, **args)
    assert retried.data["dofs"] <= 2000
    res = call("fe.voxel_static", model=BEAM, material=mat, max_dofs=2000, **args)
    v = res.accuracy["voxel_mm"]
    assert res.data["dofs"] <= 2000 and 10.0 / v == pytest.approx(round(10.0 / v), abs=1e-6)


def test_parameter_errors(mat: str) -> None:
    """No fixtures or no loads: E_PARAM_MISSING; printed without toolpath: E_PARAM_MISSING; a toolpath in model
    mode: E_PARAM_CONFLICT (retry mode=printed)."""
    load = [{"at": "box.side[+x]", "force_n": [0, 0, -10]}]
    cases = [
        ({"loads": load}, "E_PARAM_MISSING", "fixtures"),
        ({"fixtures": ["box.side[-x]"]}, "E_PARAM_MISSING", "loads"),
        ({"fixtures": ["box.side[-x]"], "loads": load, "mode": "printed"}, "E_PARAM_MISSING", "toolpath"),
    ]
    for extra, code, param in cases:
        with pytest.raises(CadError) as info:
            call("fe.voxel_static", model=BEAM, material=mat, voxel_mm=5.0, **extra)
        assert (info.value.code, info.value.param) == (code, param)
    tp = _toolpath([(0, -50.0, 0.0, 50.0, 0.0, 1.0, 1.0, 1.0)])
    with pytest.raises(CadError) as info:
        call("fe.voxel_static", model=BEAM, material=mat, toolpath=tp, fixtures=["box.side[-x]"], loads=load)
    assert info.value.code == "E_PARAM_CONFLICT" and info.value.retry == {"mode": "printed"}


def test_explicit_loads_override_load_intents(mat: str) -> None:
    """Load intents are used only when loads= is empty: the rollers come from intents, the 100 N load from the
    parameter, and an intent load of 1 N is ignored (stiffness unchanged, displacement x 100)."""
    bar, _ = fixture_model("box", x_mm=10, y_mm=10, z_mm=40)
    model = _rollers(bar)
    model = model.evolve(intents=(*model.intents, Intent("pull", "load", ("box.top",), {"force_n": [0, 0, 1]})))
    by_intent = call("fe.voxel_static", model=model, material=mat, voxel_mm=2.0)
    explicit = call(
        "fe.voxel_static", model=model, material=mat, voxel_mm=2.0, loads=[{"at": "box.top", "force_n": [0, 0, 100]}]
    )
    assert by_intent.data["stiffness_n_per_mm"] == pytest.approx(5000.0, rel=1e-6)
    assert explicit.data["max_disp_mm"] == pytest.approx(100 * by_intent.data["max_disp_mm"], rel=1e-6)


# -- trust metadata: resolution, singular places, loads, bodies ----------------------------------------------------


def test_section_rounding_widens_the_accuracy(mat: str) -> None:
    """A voxel is solid when its centre is inside, so the 10 mm walls of the cantilever (exact 2.000 mm) voxelise
    whole: at voxel 3.0 they are 3 voxels = 9 mm thick (tip +50 %, about (10/9)^4). accuracy.rel then covers the
    error and W_LOW_RESOLUTION says why; at voxel 2.5 (4 voxels exactly) rel stays 0.03 and the tip is within it."""
    args = {"fixtures": ["box.side[-x]"], "loads": [{"at": "box.side[+x]", "force_n": [0, 0, -10]}]}
    coarse = envelope("fe.voxel_static", model=BEAM, material=mat, voxel_mm=3.0, **args)
    err = abs(coarse["data"]["max_disp_mm"] / 2.0 - 1.0)
    assert err > 0.4 and coarse["accuracy"]["rel"] >= err
    assert any("thinnest wall" in w["msg"] for w in coarse["warn"] if w["code"] == "W_LOW_RESOLUTION")
    fine = call("fe.voxel_static", model=BEAM, material=mat, voxel_mm=2.5, **args)
    assert fine.accuracy["rel"] == 0.03 and fine.data["max_disp_mm"] == pytest.approx(2.0, rel=0.03)


def test_default_voxel_divides_the_thinnest_wall(mat: str) -> None:
    """Without voxel_mm and with max_dofs 3000 the cantilever needs v >= 2.77 (3 (V/v^3 + 0.75 A/v^2 + 1) <= 2700,
    V 10000, A 4200), snapped coarser to 10 / 3 so the walls are 3 whole voxels: the tip deflection (closed form
    2.000 mm) is then within the reported accuracy (fewer than 4 voxels through the wall: rel 0.1)."""
    res = call(
        "fe.voxel_static",
        model=BEAM,
        material=mat,
        max_dofs=3000,
        fixtures=["box.side[-x]"],
        loads=[{"at": "box.side[+x]", "force_n": [0, 0, -10]}],
    )
    assert res.accuracy["voxel_mm"] == pytest.approx(10.0 / 3.0, rel=1e-6) and res.data["dofs"] <= 3000
    assert res.data["max_disp_mm"] == pytest.approx(2.0, rel=res.accuracy["rel"])


def test_singular_places_are_flagged(mat: str) -> None:
    """An L-bracket (post 20 x 10 x 40, arm 40 x 10 x 5 on its top side) held at the post's bottom, 10 N down at
    the arm's tip: the peak sits on the sharp inner corner, whose stress grows without bound as the voxels shrink,
    so stress_rel is 0.5 and W_LOW_RESOLUTION names it; the clamped cantilever's peak is flagged at its support."""
    post = MeshModel.from_manifold(
        m3d.Manifold.cube((20, 10, 40)).translate((-10, -5, 0)), feature="post", roles_by_normal=True
    )
    arm = MeshModel.from_manifold(
        m3d.Manifold.cube((40, 10, 5)).translate((10, -5, 35)), feature="arm", roles_by_normal=True
    )
    bracket = post.boolean(arm, "union", feature="u1", expect_bodies=1)
    env = envelope(
        "fe.voxel_static",
        model=bracket,
        material=mat,
        voxel_mm=1.25,
        fixtures=["post.bottom"],
        loads=[{"at": "arm.side[+x]", "force_n": [0, 0, -10]}],
    )
    assert env["accuracy"]["stress_rel"] == 0.5
    assert "sharp inner corner" in env["findings"]["top"][0]["hint"]
    assert any("sharp inner corner" in w["msg"] for w in env["warn"] if w["code"] == "W_LOW_RESOLUTION")


def _bodies(*solids: MeshModel) -> MeshModel:
    """The solids as separate bodies of one model, as STEP and STL files hold parts that touch or overlap."""
    verts, tris, labels = [], [], []
    for solid in solids:
        v, t, lab = solid.arrays()
        tris.append(t.astype(np.int64) + sum(map(len, verts)))
        labels.append(lab.astype(np.int64) + max((int(x.max()) for x in labels), default=0))
        verts.append(v)
    return MeshModel.from_arrays(np.vstack(verts), np.vstack(tris), np.concatenate(labels), feature="part")


@pytest.mark.parametrize("start", [10, -10], ids=["touching", "overlapping"])
def test_an_inner_corner_between_two_bodies_is_singular_too(mat: str, start: float) -> None:
    """The bracket of the test above with post and arm as separate bodies. The voxels join them, so the corner between
    them is as sharp as in one solid, although the bodies share no edge there."""

    def block(size, at, feature):
        return MeshModel.from_manifold(m3d.Manifold.cube(size).translate(at), feature=feature, roles_by_normal=True)

    post, arm = block((20, 10, 40), (-10, -5, 0), "post"), block((50 - start, 10, 5), (start, -5, 35), "arm")
    joined, apart = post.boolean(arm, "union", feature="u1", expect_bodies=1), _bodies(post, arm)
    assert apart.bodies() == 2
    held = {"material": mat, "voxel_mm": 1.25, "fixtures": ["faces(min=z)"]}
    load = [{"at": "faces(max=x)", "force_n": [0, 0, -20]}]
    one, two = (envelope("fe.voxel_static", model=model, loads=load, **held) for model in (joined, apart))
    factor = two["data"]["safety_factor"]
    assert factor == pytest.approx(one["data"]["safety_factor"], rel=1e-6)
    assert factor * (1 - 0.15 - 0.3) > 1  # with the certainty of a flat face this would pass
    assert two["accuracy"]["stress_rel"] == one["accuracy"]["stress_rel"] == 0.5
    assert two["verdict"] == one["verdict"] == "warn"
    assert "sharp inner corner" in two["findings"]["top"][0]["hint"]
    assert any("sharp inner corner" in w["msg"] for w in two["warn"] if w["code"] == "W_LOW_RESOLUTION")


def test_point_load_is_singular_and_a_face_load_is_not(mat: str) -> None:
    """A 20 x 20 x 10 block on rollers (z on the bottom, x and y on two sides). A pressure of 1 MPa on the top gives
    uniform uniaxial compression: von Mises 1.000 MPa everywhere (the surface patches keep a constant field), no
    singular place, stress_rel 0.15, rel 0.03. 100 N at point(0,0,10) concentrates on a node: its stress and local
    dent grow as the voxels shrink, so the peak is flagged (stress_rel 0.5) and rel covers the dent
    2 (1 - nu^2) F / (pi a E), a = v / 2, here 2 x 0.91 x 100 / (pi x 0.5 x 2000) = 0.058 mm."""
    block, _ = fixture_model("box", x_mm=20, y_mm=20, z_mm=10)
    rollers = [
        {"at": "box.bottom", "dofs": "z"},
        {"at": "box.side[-x]", "dofs": "x"},
        {"at": "box.side[-y]", "dofs": "y"},
    ]
    face = call(
        "fe.voxel_static",
        model=block,
        material=mat,
        voxel_mm=1.0,
        fixtures=rollers,
        loads=[{"at": "box.top", "pressure_mpa": 1.0}],
    )
    assert face.data["max_von_mises_mpa"] == pytest.approx(1.0, rel=1e-6)
    assert face.accuracy["stress_rel"] == 0.15 and face.accuracy["rel"] == 0.03 and face.raw["singular"] is None
    args = {"model": block, "material": mat, "voxel_mm": 1.0, "fixtures": rollers}
    point_load = [{"at": "point(0,0,10)", "force_n": [0, 0, -100]}]
    point = call("fe.voxel_static", loads=point_load, **args)
    assert point.accuracy["stress_rel"] == 0.5 and "point or edge load" in (point.findings[0].hint or "")
    dent = 2 * (1 - NU**2) * 100 / (math.pi * 0.5 * E)
    assert dent == pytest.approx(0.058, abs=1e-3)
    assert point.accuracy["rel"] >= round(dent / point.data["max_disp_mm"], 4)
    env = envelope("fe.voxel_static", loads=point_load, **args)
    assert any("dent" in w["msg"] for w in env["warn"] if w["code"] == "W_LOW_RESOLUTION")


def test_rollers_as_fixture_objects(mat: str) -> None:
    """Fixtures {"at": face, "dofs": "z"} hold only the named DOFs: a 10 x 10 x 40 bar on three symmetry rollers
    with 100 N on top has the stiffness E A / L = 2000 x 100 / 40 = 5000 N/mm within 1e-6 (free lateral
    contraction), the same faces fully clamped are stiffer (negative control); bad keys or DOF letters are
    E_PARAM_TYPE on fixtures (a near key gives a retry)."""
    bar, _ = fixture_model("box", x_mm=10, y_mm=10, z_mm=40)
    load = [{"at": "box.top", "force_n": [0, 0, 100]}]
    rollers = [
        {"at": "box.bottom", "dofs": "z"},
        {"at": "box.side[-x]", "dofs": "x"},
        {"at": "box.side[-y]", "dofs": "y"},
    ]
    res = call("fe.voxel_static", model=bar, material=mat, voxel_mm=2.0, fixtures=rollers, loads=load)
    assert res.data["stiffness_n_per_mm"] == pytest.approx(5000.0, rel=1e-6)
    clamped = call(
        "fe.voxel_static",
        model=bar,
        material=mat,
        voxel_mm=2.0,
        fixtures=["box.bottom", "box.side[-x]", "box.side[-y]"],
        loads=load,
    )
    assert clamped.data["stiffness_n_per_mm"] > 2 * 5000.0
    for bad in ([{"at": "box.bottom", "dof": "z"}], [{"at": "box.bottom", "dofs": "w"}]):
        with pytest.raises(CadError) as info:
            call("fe.voxel_static", model=bar, material=mat, voxel_mm=2.0, fixtures=bad, loads=load)
        assert info.value.code == "E_PARAM_TYPE" and info.value.param == "fixtures"
    assert info.value.allowed == ("x", "y", "z", "xy", "xz", "yz", "xyz")


def test_load_cases_held_loads_and_zero_loads_are_refused(mat: str) -> None:
    """Explicit loads all act together, so a 'case' key is E_PARAM_TYPE (one call per load case); a load acting only
    on held DOFs is E_PARAM_CONFLICT (the supports would take it and nothing deforms); zero loads are E_PARAM_RANGE;
    a load half on a held face is solved with a warning naming it."""
    args = {"model": BEAM, "material": mat, "voxel_mm": 2.5, "fixtures": ["box.side[-x]"]}
    cases = [
        ([{"at": "box.side[+x]", "force_n": [0, 0, -10], "case": "a"}], "E_PARAM_TYPE"),
        ([{"at": "box.side[-x]", "force_n": [0, 0, -1000]}], "E_PARAM_CONFLICT"),
        ([{"at": "box.side[+x]", "force_n": [0, 0, 0]}], "E_PARAM_RANGE"),
    ]
    for loads, code in cases:
        with pytest.raises(CadError) as info:
            call("fe.voxel_static", loads=loads, **args)
        assert (info.value.code, info.value.param) == (code, "loads")
    env = envelope("fe.voxel_static", loads=[{"at": "box.side[-x]+box.side[+x]", "force_n": [0, 0, -10]}], **args)
    assert any("acts on held DOFs" in w["msg"] for w in env["warn"])


def _ring_and_pin() -> MeshModel:
    """A ring (r 3, bore r 1.6, 4 high) and a separate pin (r 1.2, 6 high) through its bore: 0.4 mm apart."""
    ring = MeshModel.from_manifold(
        m3d.Manifold.cylinder(4, 3, 3, 64) - m3d.Manifold.cylinder(12, 1.6, 1.6, 64).translate((0, 0, -4)),
        feature="ring",
        roles_by_normal=True,
    )
    pin = MeshModel.from_manifold(
        m3d.Manifold.cylinder(6, 1.2, 1.2, 64).translate((0, 0, -1)), feature="pin", roles_by_normal=True
    )
    return ring.boolean(pin, "union", feature="u", expect_bodies=2)


def test_a_body_fixture_holds_only_that_body(mat: str) -> None:
    """Holding the pin (bodies(nth=1): bodies sort by their bounding box, the ring's starts at x = -3) leaves the
    ring around it free: E_FE_DISCONNECTED names the ring, although the pin's bounding box covers the ring's bore
    (a body fixture used to clamp every voxel face in that box)."""
    with pytest.raises(CadError) as info:
        call(
            "fe.voxel_static",
            model=_ring_and_pin(),
            material=mat,
            voxel_mm=0.2,
            fixtures=["bodies(nth=1)"],
            loads=[{"at": "ring.surface", "force_n": [1, 0, 0]}],
        )
    assert info.value.code == "E_FE_DISCONNECTED" and "ring" in info.value.msg and "pin" not in info.value.msg


def test_bodies_closer_than_a_voxel_are_not_fused(mat: str) -> None:
    """fixture:two_boxes (cubes 0.5 mm apart): the default voxel is at most half the gap (0.25), so the unheld box_b
    is found (E_FE_DISCONNECTED on fixtures); an explicit voxel of 1 mm would join the boxes through the gap, which
    raises E_FE_DISCONNECTED on voxel_mm with the retry 0.25 instead of carrying load across it."""
    args = {"fixtures": ["box_a.bottom"], "loads": [{"at": "box_a.top", "force_n": [0, 0, -10]}]}
    with pytest.raises(CadError) as info:
        call("fe.voxel_static", model="fixture:two_boxes", material=mat, **args)
    assert info.value.code == "E_FE_DISCONNECTED" and info.value.param == "fixtures" and "box_b" in info.value.msg
    with pytest.raises(CadError) as info:
        call("fe.voxel_static", model="fixture:two_boxes", material=mat, voxel_mm=1.0, **args)
    assert info.value.code == "E_FE_DISCONNECTED" and info.value.param == "voxel_mm"
    assert info.value.retry == {"voxel_mm": 0.25}


def test_large_displacement_warns(mat: str) -> None:
    """The cantilever in a soft material (E 26 MPa) bends F L^3 / (3 E I) = 2000 / 26 x 2 = 154 mm under 10 N, more
    than its own length: W_FE_LARGE_DISPLACEMENT (critical: its marker joins the summary); at E 2000 (2 mm) no
    warning."""
    soft = {**MATERIAL, "e_mpa": 26.0}
    args = {"fixtures": ["box.side[-x]"], "loads": [{"at": "box.side[+x]", "force_n": [0, 0, -10]}], "voxel_mm": 2.5}
    with profile("material", "fe_soft", soft) as ref:
        env = envelope("fe.voxel_static", model=BEAM, material=ref, **args)
    assert env["data"]["max_disp_mm"] > 100 and "large displacement" in env["summary"]
    assert env["verdict"] == "incomplete" and env["summary"].startswith("INCOMPLETE")
    assert env["data"]["max_disp_ratio"] > 1
    assert "W_FE_LARGE_DISPLACEMENT" in [w["code"] for w in env["warn"]]
    ok = envelope("fe.voxel_static", model=BEAM, material=mat, **args)
    assert "W_FE_LARGE_DISPLACEMENT" not in [w["code"] for w in ok["warn"]]
    assert ok["verdict"] == "pass" and ok["data"]["max_disp_ratio"] < 0.05
    assert "print direction" in " ".join(w["msg"] for w in ok["warn"] if w["code"] == "W_ESTIMATE")


def test_avg_radius_vox_sets_the_patch(mat: str) -> None:
    """The d10 hole at 8 voxels per radius: a patch of 2 voxels averages more of the steep peak than 1 voxel (a
    lower peak); accuracy.stress_sensitivity is the peak with 1.5 x the patch over the reported one."""
    plate = _plate_hole(60.0, 40.0, 2.5, 10.0)
    args = {"fixtures": ["plate.side[-x]"], "loads": [{"at": "plate.side[+x]", "force_n": [100, 0, 0]}]}
    one = call("fe.voxel_static", model=plate, material=mat, voxel_mm=0.625, avg_radius_vox=1.0, **args)
    two = call("fe.voxel_static", model=plate, material=mat, voxel_mm=0.625, avg_radius_vox=2.0, **args)
    assert two.data["max_von_mises_mpa"] < one.data["max_von_mises_mpa"]
    assert 0.5 < one.accuracy["stress_sensitivity"] <= 1.05


def test_signature_and_search_find_the_op() -> None:
    """The signature line shows the two parameters a call needs (fixtures, loads) right after model, and search
    finds the op for plain words (strength, bend, deform, will it hold)."""
    from cad_for_ai.core.registry import active

    sig = active().describe("fe.voxel_static").sig
    assert sig.startswith("fe.voxel_static(model, fixtures=[], loads=[]")
    for words in ("strength", "bend", "deform", "will it hold"):
        assert "fe.voxel_static" in [e.name for e in active().find(words)], words


# -- printed mode: gcode.voxelize stubbed from synthetic beads -------------------------------------------------------


def _toolpath(beads: list[tuple[int, float, float, float, float, float, float, float]]) -> ToolpathModel:
    """Synthetic beads (layer, x0, y0, x1, y1, z_top, width, height) as an FDM toolpath (extrusion rows)."""
    b = np.asarray(beads, dtype=np.float64).reshape(-1, 8)
    n = len(b)
    length = np.hypot(b[:, 3] - b[:, 1], b[:, 4] - b[:, 2])
    cols = {
        "layer": b[:, 0].astype(np.int32),
        "x0_mm": b[:, 1],
        "y0_mm": b[:, 2],
        "x1_mm": b[:, 3],
        "y1_mm": b[:, 4],
        "z0_mm": b[:, 5],
        "z1_mm": b[:, 5],
        "feature": np.full(n, 4, dtype=np.uint8),
        "run": np.arange(n, dtype=np.int32),
        "object": np.zeros(n, dtype=np.int16),
        "feed_mm_s": np.full(n, 40.0),
        "kind": np.ones(n, dtype=np.uint8),
        "e_mm3": length * b[:, 6] * b[:, 7],
        "width_mm": b[:, 6],
        "height_mm": b[:, 7],
    }
    return ToolpathModel(cols=cols, header={"process": "fdm", "source": "synthetic"})


def _bead_voxels(tp: ToolpathModel, v: float, lo: tuple[float, float, float], shape: tuple[int, int, int]) -> dict:
    """The gcode.voxelize file layout for rectangular beads: a voxel is solid when its centre lies on a bead
    (along its segment, within w/2 across it, z_top - h < z <= z_top); dir_bin = floor(angle / 15 deg) of the bead
    covering it (255 empty); z_layer = the layer of the beads in each z-slice."""
    c = tp.cols
    ctr = [lo[a] + (np.arange(shape[a]) + 0.5) * v for a in range(3)]
    gx, gy = np.meshgrid(ctr[0], ctr[1], indexing="ij")
    occ = np.zeros(shape, dtype=bool)
    dir_bin = np.full(shape, 255, dtype=np.uint8)
    z_layer = np.full(shape[2], -1, dtype=np.int32)
    for i in range(len(c["layer"])):
        p0 = np.array([c["x0_mm"][i], c["y0_mm"][i]])
        p1 = np.array([c["x1_mm"][i], c["y1_mm"][i]])
        d = p1 - p0
        length = float(np.hypot(*d))
        t = d / length
        along = (gx - p0[0]) * t[0] + (gy - p0[1]) * t[1]
        across = -(gx - p0[0]) * t[1] + (gy - p0[1]) * t[0]
        hit2 = (along >= -1e-9) & (along <= length + 1e-9) & (np.abs(across) <= c["width_mm"][i] / 2 + 1e-9)
        ztop, h = c["z1_mm"][i], c["height_mm"][i]
        ks = np.flatnonzero((ctr[2] > ztop - h + 1e-9) & (ctr[2] <= ztop + 1e-9))
        b = int(math.degrees(math.atan2(d[1], d[0])) % 180.0 // 15.0)
        for k in ks:
            occ[:, :, k] |= hit2
            dir_bin[:, :, k][hit2] = b
            z_layer[k] = int(c["layer"][i])
    return {
        "occ": occ,
        "dir_bin": dir_bin,
        "z_layer": z_layer,
        "origin_mm": np.asarray(lo, float),
        "voxel_mm": v,
        "frame": "model",
    }


def _printed(
    mat: str, name: str, model: MeshModel, tp: ToolpathModel, v: float, lo: tuple, shape: tuple, **kw: object
) -> tuple[Result, list]:
    vox = _bead_voxels(tp, v, lo, shape)

    def fake(**params: object) -> Result:
        return Result(data={"filled_ratio": 1.0, "voxels": int(vox["occ"].sum())}, raw={"voxels": vox})

    ref = save(model, name)
    with stub_op("gcode.voxelize", fn=fake) as calls:
        res = call("fe.voxel_static", model=ref, mode="printed", toolpath=tp, material=mat, voxel_mm=v, **kw)
    return res, calls


def _bar_layers(n_layers: int, h: float, w: float, half: float, direction: str) -> list[tuple]:
    """Layers of h covering [-half, half]^2 with beads of width w along x or y (alternating when 'xy')."""
    beads = []
    for k in range(n_layers):
        along_x = direction == "x" or (direction == "xy" and k % 2 == 0)
        for j in range(round(2 * half / w)):
            c = -half + (j + 0.5) * w
            if along_x:
                beads.append((k, -half, c, half, c, (k + 1) * h, w, h))
            else:
                beads.append((k, c, -half, c, half, (k + 1) * h, w, h))
    return beads


@pytest.mark.parametrize(("direction", "rel"), [("x", 1e-3), ("xy", 0.01)])
def test_printed_bar_along_z(mat: str, direction: str, rel: float) -> None:
    """A 4 x 4 x 8 bar printed in 8 layers of 1 mm (beads 1 mm wide, voxel 0.5) on symmetry rollers, 50 N along z:
    stiffness E_z A / L with E_z = e_z_ratio E = 1500 MPa: 1500 x 16 / 8 = 3000 N/mm (one bead direction within
    0.1 %; layers alternating 0/90 deg within 1 %, their in-plane Poisson strains differ slightly)."""
    bar, _ = fixture_model("box", x_mm=4, y_mm=4, z_mm=8)
    tp = _toolpath(_bar_layers(8, 1.0, 1.0, 2.0, direction))
    res, calls = _printed(
        mat,
        "bar",
        _rollers(bar),
        tp,
        0.5,
        (-2.0, -2.0, 0.0),
        (8, 8, 16),
        loads=[{"at": "box.top", "force_n": [0, 0, 50]}],
    )
    assert calls and calls[0]["voxel_mm"] == 0.5 and calls[0]["region"] == "bar@v1::all"
    assert res.data["stiffness_n_per_mm"] == pytest.approx(EZ * E * 16 / 8, rel=rel)


def test_comparison_revoxelizes_the_same_registered_beads(mat):
    bar, _ = fixture_model("box", x_mm=2, y_mm=2, z_mm=4)
    ref = save(_rollers(bar), "printed_bar")
    toolpath = _toolpath(_bar_layers(4, 1.0, 1.0, 1.0, "x"))

    def voxelize(**params):
        pitch = params["voxel_mm"]
        shape = tuple(round(length / pitch) for length in (2, 2, 4))
        voxels = _bead_voxels(toolpath, pitch, (-1, -1, 0), shape)
        return Result(data={"filled_ratio": 1, "voxels": int(voxels["occ"].sum())}, raw={"voxels": voxels})

    with stub_op("gcode.voxelize", fn=voxelize) as calls:
        trial = call(
            "fe.voxel_static",
            model=ref,
            mode="printed",
            toolpath=toolpath,
            material=mat,
            voxel_mm=0.25,
            compare_voxel_mm=0.5,
            loads=[{"at": "box.top", "force_n": [0, 0, 4]}],
        )
    assert [row["voxel_mm"] for row in calls] == [0.5, 0.25]
    assert all(row["region"] == f"{ref}::all" for row in calls)
    assert trial.data["stiffness_n_per_mm"] == pytest.approx(EZ * E, rel=0.002)
    assert trial.data["comparison_voxel_mm"] == 0.5
    table = trial.data["grid_comparison"]
    assert all(row[-1] < 0.01 for row in table["rows"])


def test_printed_beads_along_versus_across(mat: str) -> None:
    """An 8 x 2 x 2 bar pulled along x (rollers), beads 0.5 mm wide along x versus along y (voxel 0.25): stiffness
    ratio E_along / E_across = 1 / e_across_ratio = 1.111 within 5 % (the bins' 7.5 deg centres give 1.107)."""
    bar, _ = fixture_model("box", x_mm=8, y_mm=2, z_mm=2)
    model = _rollers(bar)
    stiff = {}
    for direction in ("x", "y"):
        beads = []
        for k in range(4):
            if direction == "x":
                beads += [(k, -4.0, c, 4.0, c, (k + 1) * 0.5, 0.5, 0.5) for c in (-0.75, -0.25, 0.25, 0.75)]
            else:
                beads += [(k, c, -1.0, c, 1.0, (k + 1) * 0.5, 0.5, 0.5) for c in np.arange(-3.75, 4.0, 0.5)]
        res, _ = _printed(
            mat,
            f"bar{direction}",
            model,
            _toolpath(beads),
            0.25,
            (-4.0, -1.0, 0.0),
            (32, 8, 8),
            loads=[{"at": "box.side[+x]", "force_n": [20, 0, 0]}],
        )
        stiff[direction] = res.data["stiffness_n_per_mm"]
    assert stiff["x"] / stiff["y"] == pytest.approx(1 / EA, rel=0.05)


def test_printed_half_overlapping_layers_series_springs(mat: str) -> None:
    """A 4 x 4 x 8 bar of 4 layers of 2 mm (voxel 0.5): each layer's beads touch the layer below over half its
    area (its bottom 0.5 mm are 0.5 mm wide beads on a 1 mm pitch), the upper 1.5 mm are solid. Layers bond only where
    they overlap, so in z the slices act as springs in series: 1/k = sum v / (E_z A_s) = 4 (3 x 0.5 / (1500 x 16) +
    0.5 / (1500 x 8)) -> k = 2400 N/mm, within 10 % (the half slices spread the load over about one voxel)."""
    bar, _ = fixture_model("box", x_mm=4, y_mm=4, z_mm=8)
    beads = []
    for k in range(4):
        z0 = 2.0 * k
        beads += [(k, -2.0, c, 2.0, c, z0 + 0.5, 0.5, 0.5) for c in (-1.75, -0.75, 0.25, 1.25)]
        beads += [(k, -2.0, c, 2.0, c, z0 + 2.0, 1.0, 1.5) for c in (-1.5, -0.5, 0.5, 1.5)]
    res, _ = _printed(
        mat,
        "half",
        _rollers(bar),
        _toolpath(beads),
        0.5,
        (-2.0, -2.0, 0.0),
        (8, 8, 16),
        loads=[{"at": "box.top", "force_n": [0, 0, 50]}],
    )
    series = 1.0 / (4 * (3 * 0.5 / (EZ * E * 16) + 0.5 / (EZ * E * 8)))
    assert series == pytest.approx(2400.0)
    assert res.data["stiffness_n_per_mm"] == pytest.approx(series, rel=0.10)


def test_printed_hollow_neck_area_ratio(mat: str) -> None:
    """A 4 x 4 x 8 neck printed with two 0.5 mm walls and a hollow core versus filled solid (voxel 0.25, 16 layers of
    0.5 mm): axial stiffness ratio = filled area ratio (16 - 2^2) / 16 = 0.75 within 3 %."""
    neck, _ = fixture_model("box", x_mm=4, y_mm=4, z_mm=8)
    model = _rollers(neck)
    stiff = {}
    for fill in ("none", "solid"):
        beads = []
        for k in range(16):
            zt = (k + 1) * 0.5
            for c in (1.75, 1.25):  # two loops: outer and inner wall centre lines
                beads += [(k, -2.0, -c, 2.0, -c, zt, 0.5, 0.5), (k, -2.0, c, 2.0, c, zt, 0.5, 0.5)]
                beads += [(k, -c, -2.0, -c, 2.0, zt, 0.5, 0.5), (k, c, -2.0, c, 2.0, zt, 0.5, 0.5)]
            if fill == "solid":
                beads += [(k, -1.0, c, 1.0, c, zt, 0.5, 0.5) for c in (-0.75, -0.25, 0.25, 0.75)]
        res, _ = _printed(
            mat,
            f"neck{fill}",
            model,
            _toolpath(beads),
            0.25,
            (-2.0, -2.0, 0.0),
            (16, 16, 32),
            loads=[{"at": "box.top", "force_n": [0, 0, 20]}],
        )
        stiff[fill] = res.data["stiffness_n_per_mm"]
    assert stiff["none"] / stiff["solid"] == pytest.approx(0.75, rel=0.03)


def test_printed_interlayer_tension_counts_toward_utilisation(mat: str) -> None:
    """Pulling the printed bar along z loads every layer interface in tension: sigma_zz = F / A = 800 / 16 = 50 MPa
    there, utilisation = 50 / (0.5 x 60) = 1.67 > von Mises 50 / 50 = 1.0, so the interlayer term governs and the
    hotspot says so."""
    bar, _ = fixture_model("box", x_mm=4, y_mm=4, z_mm=8)
    tp = _toolpath(_bar_layers(8, 1.0, 1.0, 2.0, "x"))
    res, _ = _printed(
        mat,
        "pull",
        _rollers(bar),
        tp,
        0.5,
        (-2.0, -2.0, 0.0),
        (8, 8, 16),
        loads=[{"at": "box.top", "force_n": [0, 0, 800]}],
    )
    assert res.data["max_interlayer_tension_mpa"] == pytest.approx(50.0, rel=1e-3)
    assert res.data["utilisation_ratio"] == pytest.approx(50.0 / 30.0, rel=1e-3)
    assert "interlayer" in (res.findings[0].hint or "") and "(interlayer)" in (res.summary or "")
    assert res.findings[0].size == pytest.approx(res.data["utilisation_ratio"])  # the governing spot sorts first
    assert res.findings[0].value == pytest.approx(50.0, rel=1e-3) and res.findings[0].limit == pytest.approx(30.0)


def test_printed_default_voxel_fits_the_dof_cap_before_voxelising(mat: str) -> None:
    """Printed mode without voxel_mm on a 40 x 40 x 10 box sliced in 0.2 mm layers: half a layer (0.1 mm) would be
    16 M voxels (about 49 M DOFs), so the voxel asked of gcode.voxelize is bounded first by the DOF estimate,
    3 (V/v^3 + 0.75 A/v^2 + 1) <= 0.9 x max_dofs (V 16000, A 4800: v >= 0.25); an explicit voxel_mm 0.05 is
    E_TOO_LARGE before gcode.voxelize runs (the estimate names the real cap)."""
    box, _ = fixture_model("box", x_mm=40, y_mm=40, z_mm=10)
    ref = save(box, "printed_box")
    tp = _toolpath([(k, -20.0, 0.0, 20.0, 0.0, 0.2 * (k + 1), 0.45, 0.2) for k in range(50)])
    args = {"fixtures": ["box.bottom"], "loads": [{"at": "box.top", "force_n": [0, 0, 10]}]}

    def stop(**params: object) -> Result:
        raise CadError("E_CANCELLED", "probe stop", "none")

    with stub_op("gcode.voxelize", fn=stop) as calls, pytest.raises(CadError):
        call("fe.voxel_static", model=ref, mode="printed", toolpath=tp, material=mat, **args)
    v = calls[0]["voxel_mm"]
    assert v > 0.1 and estimate_dofs(16000.0, 4800.0, v) <= 0.9 * 1_500_000
    with stub_op("gcode.voxelize", fn=stop) as calls, pytest.raises(CadError) as info:
        call("fe.voxel_static", model=ref, mode="printed", toolpath=tp, material=mat, voxel_mm=0.05, **args)
    assert info.value.code == "E_TOO_LARGE" and "max_dofs 1500000 " in info.value.msg and calls == []


def test_nested_voxelize_errors_name_this_ops_parameters(mat: str) -> None:
    """An error of the nested gcode.voxelize (here its registration check, on its parameter 'region') reaches the
    caller on fe.voxel_static's own parameter 'toolpath', with the same code, message and fix."""
    box, _ = fixture_model("box", x_mm=4, y_mm=4, z_mm=8)
    ref = save(box, "twin")
    tp = _toolpath(_bar_layers(8, 1.0, 1.0, 2.0, "x"))

    def misfit(**params: object) -> Result:
        raise CadError(
            "E_TWIN_REGISTRATION", "the outer walls lie 2 mm off", "pass the model it was sliced from", param="region"
        )

    with stub_op("gcode.voxelize", fn=misfit), pytest.raises(CadError) as info:
        call(
            "fe.voxel_static",
            model=ref,
            mode="printed",
            toolpath=tp,
            material=mat,
            voxel_mm=0.5,
            fixtures=["box.bottom"],
            loads=[{"at": "box.top", "force_n": [0, 0, 10]}],
        )
    assert (info.value.code, info.value.param) == ("E_TWIN_REGISTRATION", "toolpath")
    assert "2 mm off" in info.value.msg and info.value.fix == "pass the model it was sliced from"


# -- speed -----------------------------------------------------------------------------------------------------------


@pytest.mark.slow
def test_37k_dof_solve_under_2_s(mat: str) -> None:
    """Cantilever at voxel 1.0 mm: 36663 DOFs; the whole call (assembly, CG to 1e-8, stresses) takes < 2 s
    (best of 2, imports warmed up)."""
    args = {"fixtures": ["box.side[-x]"], "loads": [{"at": "box.side[+x]", "force_n": [0, 0, -10]}]}
    call("fe.voxel_static", model=BEAM, material=mat, voxel_mm=5.0, **args)
    best = math.inf
    for f in (-10.0, -11.0):
        t0 = time.perf_counter()
        res = call(
            "fe.voxel_static",
            model=BEAM,
            material=mat,
            voxel_mm=1.0,
            fixtures=args["fixtures"],
            loads=[{"at": "box.side[+x]", "force_n": [0, 0, f]}],
        )
        best = min(best, time.perf_counter() - t0)
    assert res.data["dofs"] == 36663
    assert best < 2.0


# -- assemblies and homogenised infill ------------------------------------------------------------------------------


def test_assembly_part_qualified_refs(mat: str) -> None:
    """fixture:fe_spin_beam (ops/fe/continuum.py): the refs 'beam/...' solve the beam part placed in the assembly
    (x from 0 to 100): the cantilever closed form F L^3 / (3 E I) = 2.0 mm within 3 %; hotspot refs are part-
    qualified. Refs naming two parts raise E_PARAM_TYPE (one part per solve)."""
    from cad_for_ai.ops.fe import continuum as _continuum  # noqa: F401 - registers fixture:fe_spin_beam

    res = call(
        "fe.voxel_static",
        model="fixture:fe_spin_beam",
        material=mat,
        voxel_mm=2.5,
        fixtures=["beam/box.side[-x]"],
        loads=[{"at": "beam/box.side[+x]", "force_n": [0, 0, -10]}],
    )
    assert res.data["max_disp_mm"] == pytest.approx(2.0, rel=0.03)
    assert res.findings[0].ref is not None and res.findings[0].ref.startswith("beam/")
    assert res.raw["fem"].node_xyz[:, 0].min() == pytest.approx(0.0)
    with pytest.raises(CadError) as info:
        call(
            "fe.voxel_static",
            model="fixture:fe_spin_beam",
            material=mat,
            voxel_mm=2.5,
            fixtures=["base/all"],
            loads=[{"at": "beam/box.side[+x]", "force_n": [0, 0, -10]}],
        )
    assert info.value.code == "E_PARAM_TYPE" and info.value.param == "fixtures"


def test_homogenised_infill_softens_the_core(mat: str) -> None:
    """infill=homogenised on the cantilever (voxel 0.5): the default printer's shells (2 walls 0.42 + 0.45 mm,
    4 layers x 0.2 mm) round to 2 voxels (1 mm), the 8 x 8 mm core gets 0.15 x E. Composite section:
    I_eff = 10^4/12 - 0.85 x 8^4/12 = 543.2 mm4, so the tip deflection grows by 833.3 / 543.2 = 1.534 within 5 %
    (shear of the soft core adds a little)."""
    args = {"fixtures": ["box.side[-x]"], "loads": [{"at": "box.side[+x]", "force_n": [0, 0, -10]}]}
    solid = call("fe.voxel_static", model=BEAM, material=mat, voxel_mm=0.5, **args)
    soft = call("fe.voxel_static", model=BEAM, material=mat, voxel_mm=0.5, infill="homogenised", **args)
    i_eff = 10**4 / 12 - 0.85 * 8**4 / 12
    assert soft.data["max_disp_mm"] / solid.data["max_disp_mm"] == pytest.approx((10**4 / 12) / i_eff, rel=0.05)
    assert int((soft.raw["fem"].elem_mat == 1).sum()) == 196 * 16 * 16


def _column(ws: object) -> str:
    """col@v1, an exact column 10 x 14 x 70 mm, and base@v1, another part."""
    save(fixture_model("box", x_mm=30, y_mm=20, z_mm=8, kernel="brep")[0], "base")
    return save(fixture_model("box", x_mm=10, y_mm=14, z_mm=70, kernel="brep")[0], "col")


@pytest.mark.brep
@pytest.mark.parametrize("front", ["", "col::", "col@v1::"])
def test_an_exact_part_named_in_front_of_its_faces(mat: str, ws: object, front: str) -> None:
    """The column is held at its foot and pushed at its head with 15 N along x. The head moves
    F L^3 / (3 E I) + 1.2 F L / (G A) = 0.735 + 0.012 mm, with I = 14 x 10^3 / 12 and G = E / 2.6 (3 %: the grid), and the
    foot is what is held: the top loaded sideways and the bottom clamped, however the part is named."""
    res = call(
        "fe.voxel_static",
        model=_column(ws),
        material=mat,
        voxel_mm=2,
        fixtures=[{"at": f"{front}box.bottom", "dofs": "xyz"}],
        loads=[{"at": f"{front}faces(max=z)", "force_n": [15, 0, 0]}],
    )
    exact = 15 * 70**3 / (3 * E * 14 * 10**3 / 12) + 1.2 * 15 * 70 / (E / 2.6 * 140)
    assert res.data["max_disp_mm"] == pytest.approx(exact, rel=0.03)
    fem, fixed, force = res.raw["fem"], res.raw["fixed"], res.raw["f"]
    held, loaded = (np.unique(np.flatnonzero(dofs) // 3) for dofs in (fixed, force))
    assert np.ptp(fem.node_xyz[held, 2]) == 0 and fem.node_xyz[held, 2].max() == pytest.approx(0)
    assert fem.node_xyz[loaded, 2].min() == pytest.approx(70)


@pytest.mark.brep
@pytest.mark.parametrize("corner", ["vertex(near=(5,7,70))", "box.side[+x]^box.top"])
def test_corners_and_edges_of_an_exact_part_named_in_front(mat: str, ws: object, corner: str) -> None:
    """Single corners and edges have other numbers in the exact solid and in its triangles too: the load acts on the
    ones that are named, at x = 5 and z = 70."""
    given = {"model": _column(ws), "material": mat, "voxel_mm": 5, "fixtures": ["box.bottom"]}
    res = call("fe.voxel_static", **given, loads=[{"at": f"col::{corner}", "force_n": [0, 0, -9]}])
    at = res.raw["fem"].node_xyz[np.unique(np.flatnonzero(res.raw["f"]) // 3)]
    assert (
        len(at) >= 1
        and at[:, 0] == pytest.approx(np.full(len(at), 5))
        and at[:, 2] == pytest.approx(np.full(len(at), 70))
    )


@pytest.mark.brep
def test_a_face_of_another_part_or_version_is_refused(mat: str, ws: object) -> None:
    ref = _column(ws)
    save(fixture_model("box", x_mm=10, y_mm=15, z_mm=70, kernel="brep")[0], "col")
    good = {"fixtures": ["box.bottom"], "loads": [{"at": "box.top", "force_n": [0, 0, -9]}]}
    for model, other in ((ref, "base@v1"), (ref, "col@v2"), ("col@v2", "col@v1")):
        for param, value in (
            ("fixtures", [f"{other}::box.bottom"]),
            ("loads", [{"at": f"{other}::box.top", "force_n": [0, 0, -9]}]),
        ):
            with pytest.raises(CadError) as info:
                call("fe.voxel_static", model=model, material=mat, voxel_mm=5, **{**good, param: value})
            assert (info.value.code, info.value.param) == ("E_PARAM_CONFLICT", param)
            assert other in info.value.msg and model in info.value.msg


@pytest.mark.brep
def test_requirements_stored_with_the_name_of_their_part(mat: str, ws: object) -> None:
    """Older versions kept "col@v1::box.top" as the target of a load. The part has another name now; its load is still on
    the top and its support at the bottom."""
    _column(ws)
    column = ws.load("col").evolve(  # type: ignore[attr-defined]
        intents=(
            Intent("foot", "fixture", ("col::box.bottom",), {}),
            Intent("push", "load", ("col@v1::box.top", "col@v1::box.side[+x]"), {"force_n": [15, 0, 0]}),
        )
    )
    ws.save(column, "pillar", op="test", result=None, parent=ws.resolve("col").hash)  # type: ignore[attr-defined]
    old = call("fe.voxel_static", model="pillar", material=mat, voxel_mm=5)
    plain = call(
        "fe.voxel_static",
        model="col@v1",
        material=mat,
        voxel_mm=5,
        fixtures=["box.bottom"],
        loads=[{"at": "box.top+box.side[+x]", "force_n": [15, 0, 0]}],
    )
    assert old.data["max_disp_mm"] == pytest.approx(plain.data["max_disp_mm"], rel=1e-9)
    assert old.data["safety_factor"] == pytest.approx(plain.data["safety_factor"], rel=1e-9)
    # stored with another part, they are about the column: this part has no load and no support
    save(fixture_model("box", x_mm=10, y_mm=10, z_mm=30, kernel="brep")[0].evolve(intents=column.intents), "stone")
    with pytest.raises(CadError) as info:
        call("fe.voxel_static", model="stone", material=mat, voxel_mm=5)
    assert (info.value.code, info.value.param) == ("E_PARAM_CONFLICT", "fixtures")
    assert "col@v1" in info.value.msg and "stone@v1" in info.value.msg


def test_a_part_of_another_assembly_is_refused(mat: str, ws: object) -> None:
    """An assembly passed as the model: "<name of the assembly>::<part>/<face>" is the form with the name in front. It was
    cut off unread, so that another assembly or part went through."""
    from cad_for_ai.ops.fe import continuum as _continuum  # noqa: F401 - registers fixture:fe_spin_beam

    save(call("model.transform", model="fixture:fe_spin_beam", translate_mm=[0, 0, 5]).models["out"], "other")
    save(fixture_model("fe_spin_beam")[0], "rig")

    def solve(front: str) -> Result:
        return call(
            "fe.voxel_static",
            model="rig",
            material=mat,
            voxel_mm=5,
            fixtures=["beam/box.side[-x]"],
            loads=[{"at": f"{front}beam/box.side[+x]", "force_n": [0, 0, -10]}],
        )

    assert solve("rig::").data["max_disp_mm"] == solve("").data["max_disp_mm"] == solve("rig@v1::").data["max_disp_mm"]
    with pytest.raises(CadError) as info:
        solve("other::")
    assert (info.value.code, info.value.param) == ("E_PARAM_CONFLICT", "loads")
    assert "other@v1" in info.value.msg and "rig@v1" in info.value.msg
