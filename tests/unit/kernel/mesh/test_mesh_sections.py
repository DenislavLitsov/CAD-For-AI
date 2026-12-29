"""Sections of meshes (kernel.sections) away from flat faces: exact for the polyhedron, also where something thin, rough or
wavy passes close by the plane. The area and the length of the outline are worked out from the facets alone."""

from __future__ import annotations

import math

import manifold3d as m3
import numpy as np
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.sections import planar_section
from cad_for_ai.kernel.segment import segment
from cad_for_ai.lib.measure.sections import section_props

ROUND = 128  # facets of a circle
DISC = 0.5 * ROUND * math.sin(2 * math.pi / ROUND)  # area of a circle r 1 with so many facets


def _by_facets(corners: np.ndarray, facets: np.ndarray, z: float) -> tuple[float, float]:
    """Area and length of the outline at height z: every facet that crosses it gives one oriented step of the outline, and
    half the cross products of the steps add up to the area (Green). A corner at z itself counts as below it."""
    p = corners[facets]
    up = p[:, :, 2] > z
    cross = up.any(axis=1) & ~up.all(axis=1)
    p, up = p[cross], up[cross]
    one_up = up.sum(axis=1) == 1  # the corner that is alone on its side comes first, the other two in their order
    alone = np.where(one_up, up.argmax(axis=1), (~up).argmax(axis=1))
    p = np.take_along_axis(p, ((alone[:, None] + [0, 1, 2]) % 3)[:, :, None], axis=1)
    a, b = (
        p[:, 0, :2] + ((z - p[:, 0, 2]) / (p[:, k, 2] - p[:, 0, 2]))[:, None] * (p[:, k, :2] - p[:, 0, :2])
        for k in (1, 2)
    )
    area = 0.5 * (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) * np.where(one_up, 1, -1)
    return abs(float(area.sum())), float(np.linalg.norm(b - a, axis=1).sum())


def _from_file(solid: m3.Manifold, decimals: int | None = None) -> MeshModel:
    """The mesh as io.read has it from an STL file, with float32 corners, or from a text file with so many decimals, split into
    faces where it bends."""
    mesh = solid.to_mesh64()
    corners = np.asarray(mesh.vert_properties[:, :3], dtype=np.float32).astype(np.float64)
    if decimals is not None:
        corners = np.round(np.asarray(mesh.vert_properties[:, :3]), decimals)
    solid = m3.Manifold(m3.Mesh64(vert_properties=corners, tri_verts=mesh.tri_verts))
    return segment(MeshModel.from_manifold(solid, feature="import"))


def _in_one_file(*bodies: m3.Manifold) -> MeshModel:
    """Several bodies as io.read has them from one STL file: float32 corners, each body with its own."""
    meshes = [body.to_mesh64() for body in bodies]
    corners = np.vstack([np.asarray(mesh.vert_properties[:, :3], dtype=np.float32) for mesh in meshes])
    first = np.cumsum([0, *(len(mesh.vert_properties) for mesh in meshes)])
    tris = np.vstack([np.asarray(mesh.tri_verts, dtype=np.uint64) + int(k) for mesh, k in zip(meshes, first)])
    solid = m3.Manifold(m3.Mesh64(vert_properties=corners.astype(np.float64), tri_verts=tris.astype(np.uint64)))
    return segment(MeshModel.from_manifold(solid, feature="import"))


def _disc(h: float, r: float = 10.0) -> m3.Manifold:
    return m3.Manifold.cylinder(h, r, r, ROUND)


@pytest.mark.parametrize("h", [0.002, 0.01, 0.05, 0.08])
def test_a_thin_round_foil(h: float) -> None:
    """A foil r 10, cut half way: its wall is lower than any roughness, but it stands across the plane. Straight, and with
    the names of its faces or without them."""
    want = pytest.approx(100 * DISC, rel=1e-6)
    named = MeshModel.from_manifold(_disc(h), feature="foil")
    for foil in (named, _from_file(_disc(h)), _from_file(_disc(h).translate((40, -7, 12)))):
        z = 0.5 * (foil.bbox()[0][2] + foil.bbox()[1][2])
        sec = planar_section(foil, f"plane:z={z!r}")
        assert sec.area_mm2 == want and sec.area_mm2 == pytest.approx(_by_facets(*foil.arrays()[:2], z)[0], rel=1e-9)
        assert len(sec.loops) == 1


def test_a_thin_pad_and_a_shallow_mark() -> None:
    """A copper pad r 10, 0.035 mm thick, on a board 60 x 40, and a round mark 0.03 mm deep in one: in the pad there is the pad
    alone, in the mark the plate has its hole, and only at the face of the board itself both sides count."""
    board = m3.Manifold.cube((60, 40, 1.6))
    pad = _from_file(board + _disc(0.035).translate((30, 20, 1.6)))
    mark = _from_file(board - _disc(1).translate((24, 18, 1.57)))
    for model, z, want, holes in (
        (pad, 1.6175, 100 * DISC, 0),
        (pad, 1.61, 100 * DISC, 0),
        (pad, 1.635, 100 * DISC, 0),
        (pad, 1.6, 2400, 0),
        (pad, 1.59, 2400, 0),
        (mark, 1.6, 2400 - 100 * DISC, 1),
        (mark, 1.58, 2400 - 100 * DISC, 1),
        (mark, 1.57, 2400, 0),
        (mark, 1.56, 2400, 0),
    ):
        p = section_props(planar_section(model, f"plane:z={z}"))
        assert p.area_mm2 == pytest.approx(want, rel=1e-6) and (p.regions, p.holes) == (1, holes), z


def _relief(heights: np.ndarray, step: float) -> MeshModel:
    """A plate whose top is a field of heights over a grid."""
    n, k = heights.shape
    x, y = np.meshgrid(np.arange(n) * step, np.arange(k) * step, indexing="ij")
    top = np.column_stack([x.ravel(), y.ravel(), heights.ravel()])
    at = np.arange(n * k).reshape(n, k)
    a, b, c, d = at[:-1, :-1].ravel(), at[1:, :-1].ravel(), at[1:, 1:].ravel(), at[:-1, 1:].ravel()
    rim = np.concatenate([at[:-1, 0], at[-1, :-1], at[:0:-1, -1], at[0, :0:-1]])
    after = np.roll(rim, -1)
    under = n * k
    tris = [np.column_stack(t) for t in ((a, b, c), (a, c, d))]
    tris += [np.column_stack(t) + under for t in ((a, c, b), (a, d, c))]
    tris += [np.column_stack([rim, rim + under, after + under]), np.column_stack([rim, after + under, after])]
    corners = np.vstack([top, top * [1, 1, 0]])
    solid = m3.Manifold(m3.Mesh64(vert_properties=corners, tri_verts=np.vstack(tris).astype(np.uint64)))
    assert solid.status() == m3.Error.NoError and solid.volume() > 0
    return _from_file(solid)


def _same_as_the_facets(model: MeshModel, heights: np.ndarray) -> None:
    for z in heights.tolist():
        area, length = _by_facets(*model.arrays()[:2], z)
        p = section_props(planar_section(model, f"plane:z={z!r}"))
        assert area > 1 and (p.area_mm2, p.perimeter_mm) == pytest.approx((area, length), rel=1e-6), z


def test_a_rough_plate() -> None:
    """The top is rough by 0.1 mm: at every height through it, many facets lie within 0.04 mm of the plane."""
    rng = np.random.default_rng(5)
    _same_as_the_facets(_relief(2 + 0.1 * rng.random((120, 120)), 0.4), np.linspace(2.003, 2.095, 15))


def test_a_picture_with_a_grain() -> None:
    """A photo in relief: soft hills of 1.2 mm with a grain of 0.03 mm."""
    rng = np.random.default_rng(5)
    x, y = np.meshgrid(np.arange(200) * 0.3, np.arange(200) * 0.3, indexing="ij")
    hills = 2 + 0.6 * np.sin(x / 7) * np.cos(y / 9) + 0.03 * rng.standard_normal(x.shape)
    _same_as_the_facets(_relief(hills, 0.3), np.linspace(1.45, 2.55, 15))


def test_a_lattice() -> None:
    """A gyroid wall in a cube of 16 mm, without any flat face inside. Here and there a patch of it is level with the plane."""

    def wall(x: float, y: float, z: float) -> float:
        k = 2 * math.pi / 8
        field = (
            math.sin(k * x) * math.cos(k * y) + math.sin(k * y) * math.cos(k * z) + math.sin(k * z) * math.cos(k * x)
        )
        return 0.6 - abs(field)

    lattice = _from_file(m3.Manifold.level_set(wall, (0, 0, 0, 16, 16, 16), 0.5))
    _same_as_the_facets(lattice, np.linspace(0.3, 15.7, 60))


def _matrix(turn: tuple[float, float, float]) -> np.ndarray:
    """What Manifold.rotate does to a point: columns are the turned axes."""
    return np.asarray(m3.Manifold.cube((1, 1, 1)).rotate(turn).to_mesh64().vert_properties, dtype=float)[[4, 2, 1]].T


@pytest.mark.parametrize("turn", [(20, 35, 10), (77, -12, 143)])
def test_only_the_face_in_the_plane_is_moved_onto_it(turn: tuple[float, float, float]) -> None:
    """A turned plate with a boss, from a file, and beside it a flat cone (slope 1 : 100). The corners of the plate's top lie up to
    0.00001 mm off its plane. The plate counts in full there, and the cone is cut in the plane itself: 0.00001 mm lower its area
    would be 0.2 mm2 larger. The area of the cone comes from its facets as the file holds them."""
    from cad_for_ai.kernel.model import Selection

    plate = m3.Manifold.cube((60, 40, 4)) + _disc(5).translate((30, 20, 4))
    cone = m3.Manifold.cylinder(0.6, 60, 0, ROUND).translate((130, 20, 3.7))
    axes = _matrix(turn)
    assert axes.T @ axes == pytest.approx(np.eye(3), abs=1e-12)
    both, alone = (_from_file(part.rotate(turn)) for part in (plate + cone, cone))
    frame = {"origin_mm": axes @ (0, 0, 4), "x_dir": axes[:, 0], "normal": axes[:, 2]}
    p = section_props(planar_section(both, Selection(both, "plane", (), (), geometry=frame)))
    corners, facets, _ = alone.arrays()
    assert (p.regions, p.holes) == (2, 0)
    assert p.area_mm2 == pytest.approx(2400 + _by_facets(corners @ axes, facets, 4.0)[0], abs=2e-3)


@pytest.mark.parametrize("turn", [(0, 0, 0), (0, 0, 20), (20, 35, 10), (77, -12, 143)])
def test_bodies_of_a_file_that_touch_leave_no_slits(turn: tuple[float, float, float]) -> None:
    """A plate 40 x 30 with a bolt that fills its hole, and a block 20 x 30 against its side: three bodies of one file, turned. The
    file rounds every corner, so their walls miss each other by a few millionths of a millimetre. They touch all the same: one
    region of 60 x 30 mm without a hole, and 0.01 mm of air between two bodies is air."""
    from cad_for_ai.kernel.model import Selection

    plate, block = m3.Manifold.cube((40, 30, 10)), m3.Manifold.cube((20, 30, 10))
    hole, bolt = _disc(12, 5).translate((14, 12, -1)), _disc(20, 5).translate((14, 12, -5))
    axes = _matrix(turn)
    frame = {"origin_mm": axes @ (0, 0, 5), "x_dir": axes[:, 0], "normal": axes[:, 2]}
    for air, want in ((0.0, (1800, 180, 1, 0)), (0.01, (1800, 240, 2, 0))):
        model = _in_one_file(*(q.rotate(turn) for q in (plate - hole, bolt, block.translate((40 + air, 0, 0)))))
        assert len(model.body_manifolds()) == 3
        sec = planar_section(model, Selection(model, "plane", (), (), geometry=frame))
        p = section_props(sec)
        assert (p.area_mm2, p.perimeter_mm) == pytest.approx(want[:2], rel=1e-5) and (p.regions, p.holes) == want[2:]
        assert abs(sec.area_mm2 - 1800) < max(sec.tol_mm2, 1e-3) < 0.01


@pytest.mark.parametrize("turn", [(20, 35, 10), (77, -12, 143)])
@pytest.mark.parametrize(("r", "h", "decimals", "off", "limit"), [(17, 3, None, 1e-4, 1e-3), (10, 0.25, 3, 1.5, 6)])
def test_an_outline_that_is_widest_in_the_plane(
    r: float, h: float, decimals: int | None, off: float, limit: float, turn: tuple[float, float, float]
) -> None:
    """A turned disc from a file, r 20 half way up and thinner towards both ends, with a pocket down to half its height. In the
    plane of the pocket's floor the disc is widest, so a hair beside the plane there is less (in the flat one, whose corners
    end after three decimals, 6 mm2): the section is the full r 20, and the accuracy covers what the rounding changes."""
    disc = m3.Manifold.cylinder(h, r, 20, ROUND) + m3.Manifold.cylinder(h, 20, r, ROUND).translate((0, 0, h))
    model = _from_file((disc - _disc(h, 8).translate((1, 0, h))).rotate(turn), decimals)
    faces = [f for f in map(model.face_props, model.label_groups()) if f.type == "plane"]
    (floor,) = [f for f in faces if abs(f.area_mm2 - 64 * DISC) < 0.01]
    sec = planar_section(model, f"plane({floor.name})")
    assert abs(sec.area_mm2 - 400 * DISC) < min(sec.tol_mm2, off) and sec.tol_mm2 < limit and len(sec.loops) == 1
