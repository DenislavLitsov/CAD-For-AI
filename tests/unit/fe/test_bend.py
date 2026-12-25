"""Unit tests of lib/fe/bend.py: radius and corners of the surface, read from the facets."""

from __future__ import annotations

import math
import tracemalloc
from types import SimpleNamespace

import manifold3d as m3d
import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from cad_for_ai.kernel.convert import to_mesh
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.fe.bend import Bends
from cad_for_ai.lib.fe.loads import surface_index
from cad_for_ai.testing import call, fixture_model


def _bend_parts():
    """(name, solid, points on one of its hollow round faces, radius)."""
    cube, pin = m3d.Manifold.cube, m3d.Manifold.cylinder
    turn = np.linspace(0, 2 * math.pi, 9)[:-1] + 0.03
    around = np.column_stack([10 + 5 * np.cos(turn), 10 + 5 * np.sin(turn), np.linspace(2, 8, 8)])
    for facets in (12, 16, 128):
        yield f"{facets} facets", cube((20, 20, 10)) - pin(30, 5, 5, facets).translate((10, 10, -5)), around, 5
    cut = cube((20, 20, 10)) - pin(30, 5, 5, 128).translate((10, 10, -5))
    for k in range(4):
        cut = cut - cube((40, 0.4, 1)).rotate((9, 0, 40 * k)).translate((3 * k - 3, 2 * k, 1 + 2 * k))
    yield "cut into slivers", cut, around, 5
    # an L with a fillet of 1 mm: extruded, all its sides are one face, and revolved it is the foot of a round post
    arc = np.linspace(0, math.pi / 2, 24)
    fillet = np.column_stack([7 - np.sin(arc), 7 - np.cos(arc)])
    outline = m3d.CrossSection([[(0, 0), (20, 0), (20, 6), *map(tuple, fillet), (6, 20), (0, 20)]])
    x, y = fillet[4:20:2].T
    yield "outline in one face", outline.extrude(8), np.column_stack([x, y, np.linspace(1, 7, 8)]), 1
    yield "foot of a post", outline.revolve(128), np.column_stack([x * np.cos(turn), x * np.sin(turn), y]), 1


@pytest.mark.parametrize("bits", [64, 32])
@pytest.mark.parametrize("part", list(_bend_parts()), ids=lambda part: part[0])
def test_bend_reads_the_radius_of_every_hollow(part, bits) -> None:
    """The radius comes from the facets, whatever face they belong to, also on a turned part and with the coordinates of
    an STL file."""
    _, solid, points, radius = part
    frame = Rotation.from_euler("xyz", (20, -35, 10), degrees=True).as_matrix() if bits == 32 else np.eye(3)
    mesh = MeshModel.from_manifold(solid.transform(np.column_stack([frame, np.zeros(3)])), feature="part")
    verts, tris, labels = mesh.arrays()
    rounded = SimpleNamespace(arrays=lambda: (verts.astype(f"float{bits}").astype(float), tris, labels))
    surface = Bends(rounded)
    for at in points:
        assert surface.at(frame @ at, 0.1) == (pytest.approx(radius, rel=0.02), False)


def test_bend_sums_uneven_facets() -> None:
    """A wall between rims of 40 and 64 points, as the exact kernel divides a cut cylinder: its triangles lie askew, and
    near a rim every other one is narrow. A single pair of them can give a tenth of the radius of 2 mm."""
    low, high = (np.arange(n + 1) * 2 * math.pi / n for n in (40, 64))
    turn = np.concatenate([low, high])
    verts = np.column_stack([2 * np.cos(turn), 2 * np.sin(turn), np.repeat([0.0, 10.0], [41, 65])])
    tris, i, j = [], 0, 0
    while i < 40 or j < 64:
        if j == 64 or (i < 40 and low[i + 1] <= high[j + 1]):
            tris.append((i, 41 + j, i + 1))
            i += 1
        else:
            tris.append((i, 41 + j, 41 + j + 1))
            j += 1
    wall = SimpleNamespace(arrays=lambda: (verts, np.array(tris), np.ones(len(tris))))
    for angle in (0.4, 1.7, 2.9, 4.4):
        for z in (1.0, 5.0, 8.0):
            radius, corner = Bends(wall).at(np.array([2 * math.cos(angle), 2 * math.sin(angle), z]), 0.2)
            assert radius == pytest.approx(2, rel=0.25) and not corner


def _bodies(*solids, frame=None, bits=64) -> MeshModel:
    """The solids as separate bodies of one model."""
    verts, tris = [], []
    for solid in solids:
        v, t, _ = MeshModel.from_manifold(solid, feature="part").arrays()
        tris.append(t.astype(np.int64) + sum(map(len, verts)))
        verts.append(v @ (np.eye(3) if frame is None else frame).T)
    return MeshModel.from_arrays(np.vstack(verts).astype(f"float{bits}").astype(float), np.vstack(tris), feature="part")


def _block(low, high):
    return m3d.Manifold.cube(tuple(np.subtract(high, low))).translate(low)


@pytest.mark.brep
@pytest.mark.parametrize(("tol_mm", "angle_deg"), [(0.01, 2.0), (0.02, 8.0)])
def test_bend_reads_a_ball_at_its_pole_and_seam(tol_mm, angle_deg) -> None:
    """The facets of an exact ball are micrometres wide near its pole and along its seam, and some fold the wrong way.
    A pit still has the radius of its ball there, and a ball that stands out has none."""
    ball = call("part.primitive", shape="sphere", r_mm=4, feature="ball").models["out"]
    block = call("part.primitive", shape="box", size_mm=[30, 24, 12], feature="block").models["out"]
    low = min(z for _, _, z in ball.bbox())
    top = max(z for _, _, z in block.bbox())
    ball = call("model.transform", model=ball, translate_mm=[0, 0, top - low - 4]).models["out"]
    turn, down = np.meshgrid(np.radians([0, 25, 90, 180, 300]), np.radians([0, 0.5, 3, 10, 30, 60, 80]))
    out = np.stack([np.sin(down) * np.cos(turn), np.sin(down) * np.sin(turn), -np.cos(down)], axis=-1).reshape(-1, 3)
    pit = call("part.boolean", a=block, b=ball, op="cut").models["out"]
    for solid, radius in ((pit, pytest.approx(4, rel=0.33)), (ball, math.inf)):
        surface = Bends(to_mesh(solid, tol_mm=tol_mm, angle_deg=angle_deg))
        for at in np.array([0, 0, top]) + 4 * out:
            assert surface.at(at, 0.1) == (radius, False)


def test_bend_reads_a_fillet_of_two_facets() -> None:
    """The coarsest round: three edges of 30 degrees, 2 mm apart. The first and the last belong to it as well."""
    step = 2 * np.cumsum(
        [[0, 0], [math.sin(math.radians(30)), -math.cos(math.radians(30))], [math.cos(math.radians(30)), -0.5]], axis=0
    )
    edges = np.array([10, 20]) + step
    solid = m3d.CrossSection(
        [[(0, 0), (40, 0), (40, edges[2, 1]), *map(tuple, edges[::-1]), (10, 40), (0, 40)]]
    ).extrude(8)
    surface = Bends(_bodies(solid))
    for x, y in edges:
        assert surface.at(np.array([x, y, 4]), 0.1) == (pytest.approx(2 / math.radians(30), rel=0.01), False)


def test_bend_reads_a_ball_of_few_facets() -> None:
    """With 32 facets around it a cut often passes beside a point where six facets meet. The two folds there lie close
    together between long flat pieces, but they are no small fillet."""
    pit = _bodies(_block((0, 0, 0), (40, 40, 20)) - m3d.Manifold.sphere(5, 32).translate((20, 20, 20)))
    out = np.random.default_rng(1).normal(size=(40, 3)) * [1, 1, -1]
    out[:, 2] = -abs(out[:, 2])
    surface = Bends(pit)
    for way in out / np.linalg.norm(out, axis=1)[:, None]:
        radius, corner = surface.at(np.array([20, 20, 20]) + 5 * way, 0.1)
        assert 3 < radius < 6 and not corner


def _narrowing(angle, radius=0.0):
    """A bar 10 mm thick that narrows from 40 to 20 mm at this angle and widens again 40 mm further on. (solid, middle of
    the first inner edge). With a radius that edge is a fillet."""
    slope = 10 / math.tan(math.radians(angle))
    x = np.cumsum([0, 20, slope, 40, slope, 20])
    upper = list(zip(x, (20, 20, 10, 10, 20, 20)))
    if radius:
        half = math.radians(angle) / 2
        turn = np.linspace(-2 * half, 0, 24)
        centre = np.array([x[2] + radius * math.tan(half), 10 + radius])
        upper[2:3] = [tuple(centre + radius * np.array([math.sin(t), -math.cos(t)])) for t in turn]
    outline = [(a, -b) for a, b in upper] + upper[::-1]
    at = np.array([x[2], 10.0, 5.0])
    if radius:
        at[:2] = centre + radius * np.array([-math.sin(half), -math.cos(half)])
    return m3d.CrossSection([outline]).extrude(10), at


@pytest.mark.parametrize(("angle", "corner"), [(15, False), (25, True), (30, True), (45, True)])
def test_an_edge_between_flat_faces_has_no_radius(angle, corner) -> None:
    """From 20 degrees on it is a corner: with a fillet of 0.5 mm its stress is 40 % higher than coarse elements read it.
    The other inner edge, 40 mm further on, does not make a round of it, and a fillet has its radius at every angle."""
    solid, edge = _narrowing(angle)
    assert Bends(_bodies(solid)).at(edge, 0.1) == (math.inf, corner)
    solid, middle = _narrowing(angle, 1.0)
    assert Bends(_bodies(solid)).at(middle, 0.1) == (pytest.approx(1, rel=0.08), False)


def test_bend_tells_a_corner_from_flat_and_outward_places() -> None:
    """An L of two boxes: two faces meet inwards at its inner edge only. Its outer edges bulge, its faces are flat."""
    ell = m3d.Manifold.cube((40, 10, 5)) + m3d.Manifold.cube((5, 10, 30))
    surface = Bends(MeshModel.from_manifold(ell, feature="part", roles_by_normal=True))
    assert surface.at(np.array([5.0, 5.0, 5.0]), 0.1) == (math.inf, True)
    assert surface.at(np.array([6.0, 5.0, 5.0]), 0.1) == (math.inf, False)  # a millimetre beside the edge
    assert surface.at(np.array([6.0, 5.0, 5.0]), 1.5) == (math.inf, True)
    for at in ((40.0, 5.0, 5.0), (0.0, 5.0, 12.0), (20.0, 5.0, 0.0)):
        assert surface.at(np.array(at), 0.1) == (math.inf, False)
    tube = Bends(fixture_model("tube", od_mm=40, id_mm=20, h_mm=10)[0])
    assert tube.at(np.array([10.0, 0.0, 5.0]), 0.1) == (pytest.approx(10, rel=0.02), False)
    assert tube.at(np.array([20.0, 0.0, 5.0]), 0.1) == (math.inf, False)


def test_an_edge_beside_an_outward_round_is_a_corner() -> None:
    """A slope of 25 degrees rises from a flat floor and bends over into the top. The many small outward bends there do
    not make a round of the edge at its foot."""
    turn = np.radians(np.linspace(-25, 0, 13))
    foot = np.array([20, 10])
    crown = (
        foot
        + 2 * np.array([math.cos(turn[0]), -math.sin(turn[0])])
        - 10 * np.array([math.sin(turn[0]), math.cos(turn[0])])
    )
    over = [tuple(crown + 10 * np.array([math.sin(t), math.cos(t)])) for t in turn]
    outline = [(0, 0), (40, 0), (40, over[-1][1]), *over[::-1], tuple(foot), (0, 10)]
    solid = m3d.CrossSection([outline]).extrude(8)
    assert Bends(_bodies(solid)).at(np.array([20, 10, 4]), 0.1) == (math.inf, True)


@pytest.mark.parametrize("bits", [64, 32])
@pytest.mark.parametrize("foot", [8, 0, 7], ids=["touching", "overlapping", "sunk"])
def test_two_bodies_meet_in_a_corner(foot, bits) -> None:
    """A post on a plate as two bodies, also turned and with the coordinates of an STL file. They share no edge, but the
    corner lies where the wall of the post stands on the plate, and nowhere else."""
    frame = Rotation.from_euler("xyz", (20, -35, 10), degrees=True).as_matrix() if bits == 32 else np.eye(3)
    post = _block((10, 0, foot), (18, 16, 40))
    mesh = _bodies(_block((0, 0, 0), (40, 16, 8)), post, frame=frame, bits=bits)
    index, surface = surface_index(mesh, 0.5), Bends(mesh)

    def meets(*at):
        assert not surface.at(frame @ at, 2.5)[1]  # no edge of either body shows it
        return surface.meets(index, frame @ at, 2.5, 0.9)

    assert mesh.bodies() == 2
    assert meets(18, 8, 8) and meets(20, 1, 8) and meets(18, 15, 9.5) and meets(10, 8, 8)
    assert not meets(22, 8, 8) and not meets(18, 8, 12)
    assert not meets(14, 0, 8) and not meets(14, 16, 8)  # both side faces lie in one plane there
    assert not meets(18, 8, 40) and not meets(40, 8, 8) and not meets(30, 8, 0)  # outer edges, flat


def test_a_corner_that_a_third_body_fills_is_none() -> None:
    """A fillet of 4 mm that is a body of its own. The wall and the plate still meet behind it, inside the part."""
    plate, post = _block((0, 0, 0), (40, 16, 8)), _block((0, 0, 8), (8, 16, 40))
    fillet = _block((8, 0, 8), (12, 16, 12)) - m3d.Manifold.cylinder(40, 4, 4, 128).rotate((90, 0, 0)).translate(
        (12, 30, 12)
    )
    middle = np.array([12 - 8**0.5, 8, 12 - 8**0.5])
    for solids, corner in (((plate, post), True), ((plate, post, fillet), False)):
        mesh = _bodies(*solids)
        surface = Bends(mesh)
        assert surface.meets(surface_index(mesh, 0.5), middle, 2.5, 0.9) is corner
        assert surface.at(middle, 0.1) == ((math.inf if corner else pytest.approx(4, rel=0.02)), False)


@pytest.mark.parametrize(("gap", "corner"), [(0.5, True), (1.0, False)])
def test_bodies_meet_only_across_a_gap_that_voxels_close(gap, corner) -> None:
    pair = _bodies(_block((0, 0, 0), (20, 20, 8)), _block((0, 0, 8 + gap), (20, 20, 20)))
    assert Bends(pair).meets(surface_index(pair, 0.5), np.array([0, 10, 8]), 2.5, 0.9) is corner


def test_one_body_meets_itself_only_across_a_narrow_slot() -> None:
    """The walls of a hole and the two sides of a thin plate are no corner, also next to a second body. A slot thinner
    than a voxel is one."""
    drilled = _block((0, 0, 0), (20, 20, 4)) - m3d.Manifold.cylinder(20, 1.5, 1.5, 64).translate((10, 10, -5))
    beside = _block((12, 0, 0), (30, 20, 4))  # in contact with the plate 0.5 mm from the hole, all faces in one plane
    part = drilled - _block((12, -1, -1), (21, 21, 5))
    thin = _block((0, 0, 0), (20, 20, 0.5))
    slotted = _block((0, 0, 0), (20, 20, 10)) - _block((-1, 9.8, 4), (21, 10.2, 11))
    for solids, at, corner in (
        ([drilled], (11.5, 10, 2), False),
        ([part, beside], (11.5, 10, 4), False),
        ([thin], (10, 0, 0.25), False),
        ([slotted], (10, 9.8, 10), True),
    ):
        mesh = _bodies(*solids)
        assert Bends(mesh).meets(surface_index(mesh, 0.5), np.array(at, float), 2.5, 0.9) is corner


@pytest.mark.brep
def test_a_hole_beside_a_second_body_needs_little_memory() -> None:
    """The facets of an exact hole are narrow, and their samples lie so close together that a list of all pairs within a
    voxel takes many gigabytes."""
    block = call("part.primitive", shape="box", size_mm=[30, 20, 10], feature="block").models["out"]
    drilled = call("part.hole", model=block, face="block.top", at_mm=[[0, 0]], diameter_mm=3).models["out"]
    drilled = to_mesh(drilled, tol_mm=0.01, angle_deg=2.0)
    (_, _, _), (x, y, z) = drilled.bbox()
    mesh = _bodies(drilled.manifold, _block((2, -y, z), (x, y, z + 10)))
    index, surface = surface_index(mesh, 0.5), Bends(mesh)
    tracemalloc.start()
    try:
        assert surface.meets(index, np.array([1.5, 0, z]), 2.5, 0.9)
        assert tracemalloc.get_traced_memory()[1] < 2e8
    finally:
        tracemalloc.stop()
