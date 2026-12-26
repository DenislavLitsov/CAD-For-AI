"""Unit tests of kernel/weld.py: bodies that share corners stay bodies of their own when a list of triangles is welded by
position. The volumes are those of the boxes that each case is made of."""

from __future__ import annotations

from itertools import pairwise

import manifold3d
import numpy as np
import pytest

from cad_for_ai.kernel.bodies import shells
from cad_for_ai.kernel.surface import SurfaceModel

Part = tuple[np.ndarray, np.ndarray]


def _box(lo: tuple[float, ...], hi: tuple[float, ...], rng: np.random.Generator) -> Part:
    """A box that faces outwards; each side is cut along the one or the other diagonal."""
    corners = np.array([(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tris = []
    for a, b, c, d in quads:
        tris += [(a, b, c), (a, c, d)] if rng.random() < 0.5 else [(a, b, d), (b, c, d)]
    return np.asarray(lo, float) + corners * (np.asarray(hi, float) - np.asarray(lo, float)), np.array(tris)


def _inside_out(part: Part) -> Part:
    return part[0], part[1][:, ::-1]


def _solid(m: manifold3d.Manifold) -> Part:
    mesh = m.to_mesh64()
    return np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts).astype(int)


def _welded(
    parts: list[Part],
    rng: np.random.Generator,
    turn: np.ndarray,
    off: float = 0.0,
    decimals: int | None = None,
    at: tuple[float, ...] = (3.0, -2.0, 7.0),
) -> Part:
    """The triangles of all parts in random order over one corner per position, as from an STL file: turned, moved to `at` and
    rounded to float32 like there, or to so many decimals. off: how far each corner is moved then, those of touching bodies
    together."""
    first = np.cumsum([0, *(len(v) for v, _ in parts)])
    key, same = np.unique(np.round(np.vstack([v for v, _ in parts]), 9), axis=0, return_inverse=True)
    corners = key @ turn.T + at
    corners = corners.astype(np.float32).astype(float) if decimals is None else np.round(corners, decimals)
    verts = corners[same.reshape(-1)]
    tris = np.vstack([t + n for (_, t), n in zip(parts, first)])
    tris = np.array([np.roll(t, k) for t, k in zip(tris[rng.permutation(len(tris))], rng.integers(0, 3, len(tris)))])
    own, index = np.unique(verts, axis=0, return_inverse=True)
    return own + rng.normal(size=own.shape) * off, index.reshape(-1)[tris]


def _turn(rng: np.random.Generator) -> np.ndarray:
    turn = np.linalg.qr(rng.normal(size=(3, 3)))[0]
    return turn * np.sign(np.linalg.det(turn))


def _enclosed(part: Part) -> float:
    a, b, c = (part[0][part[1][:, k]] for k in range(3))
    return float(np.einsum("ij,ij->", a, np.cross(b, c)) / 6)


def _volumes(part: Part) -> list[float]:
    """The signed volume of each shell of what the triangles become."""
    verts, tris, _ = SurfaceModel(verts=part[0], tris=part[1]).to_mesh(as_stored=True).arrays()
    a, b, c = (np.asarray(verts)[tris[:, k]] for k in range(3))
    found = np.bincount(shells(tris, len(verts)), weights=np.einsum("ij,ij->i", a, np.cross(b, c)) / 6)
    return sorted(found.tolist())


def _grid(n: int, keep) -> list[tuple[tuple[float, ...], tuple[float, ...]]]:
    cells = [(i, j, k) for i in range(n) for j in range(n) for k in range(n) if keep(i, j, k)]
    return [((10 * i, 10 * j, 10 * k), (10 * i + 10, 10 * j + 10, 10 * k + 10)) for i, j, k in cells]


# case -> boxes that face outwards, boxes that face inwards
TOUCHING = {
    "face to face": ([((0, 0, 0), (10, 10, 10)), ((10, 0, 0), (20, 10, 10))], []),
    "a common edge": ([((0, 0, 0), (10, 10, 10)), ((10, 10, 0), (20, 20, 10))], []),
    "a common corner": ([((0, 0, 0), (10, 10, 10)), ((10, 10, 10), (20, 20, 20))], []),
    "eight cubes round a corner": (_grid(2, lambda i, j, k: True), []),
    "a chequered block": (_grid(3, lambda i, j, k: (i + j + k) % 2 == 0), []),
    "the neighbour inside out": ([((0, 0, 0), (10, 10, 10))], [((10, 0, 0), (20, 10, 10))]),
    "a cube in a room of its size": ([((0, 0, 0), (30, 30, 30)), ((10, 10, 10), (20, 20, 20))], [((10, 10, 10), (20, 20, 20))]),
    "twice": ([((0, 0, 0), (10, 20, 30))] * 2, []),
    "three times": ([((0, 0, 0), (10, 20, 30))] * 3, []),
    "both ways": ([((0, 0, 0), (10, 20, 30))], [((0, 0, 0), (10, 20, 30))]),
    "a layer in the top of a plate": ([((0, 0, 0), (60, 20, 3)), ((0, 0, 2), (60, 20, 3))], []),
    "a bar in the edge of a block": ([((0, 0, 0), (60, 20, 30)), ((0, 0, 0), (60, 5, 5))], []),
    "two bars that cross in the edge of a block": (
        [((0, 0, 0), (60, 20, 30)), ((0, 0, 0), (60, 5, 5)), ((0, 0, 0), (60, 3, 9))],
        [],
    ),
}  # fmt: skip


@pytest.mark.parametrize("case", TOUCHING)
def test_bodies_that_share_corners_stay_apart(case: str) -> None:
    """Every body comes out as one shell with its own volume, whichever way the triangles are listed: at an edge that is used
    four times and more, the triangles belong together that enclose material. In a third of the cases the corners are off by
    a millionth of a millimetre, so that two walls that lie on each other do so only nearly."""
    rng = np.random.default_rng(len(case))
    outward, inward = TOUCHING[case]
    size = [float(np.prod(np.subtract(hi, lo))) for lo, hi in outward] + [
        -float(np.prod(np.subtract(hi, lo))) for lo, hi in inward
    ]
    for seed in range(30):
        parts = [_box(lo, hi, rng) for lo, hi in outward] + [_inside_out(_box(lo, hi, rng)) for lo, hi in inward]
        turn = _turn(rng) if seed % 3 == 0 else np.eye(3)
        found = _volumes(_welded(parts, rng, turn, off=1e-6 if seed % 3 == 1 else 0.0))
        assert found == pytest.approx(sorted(size), rel=1e-4), seed


@pytest.mark.parametrize("case", ["face to face", "a common edge", "eight cubes round a corner", "a chequered block"])
def test_a_file_that_is_inside_out_comes_apart_as_well(case: str) -> None:
    """All bodies the wrong way round, as after a mirror: at a common edge that looks like good bodies in the places between
    them, but what hangs together tells, and so does the volume of the file."""
    rng = np.random.default_rng(4)
    for _ in range(12):
        parts = [_inside_out(_box(lo, hi, rng)) for lo, hi in TOUCHING[case][0]]
        assert _volumes(_welded(parts, rng, _turn(rng))) == pytest.approx([-1000.0] * len(parts), rel=1e-4)


def test_one_body_inside_out_among_others_that_touch() -> None:
    """The common face of a good body and one that is inside out is there twice and looks the same way: every edge of it can
    be read two ways. The volumes tell that each body got its own faces, whichever one is inside out."""
    rng = np.random.default_rng(6)
    for case in ("face to face", "eight cubes round a corner", "a chequered block"):
        boxes = TOUCHING[case][0]
        for k in range(min(len(boxes), 8)):
            parts = [_box_with_middles(lo, hi, rng, 0.4 * (k % 2))[0] for lo, hi in boxes]
            parts[k] = _inside_out(parts[k])
            found = _volumes(_welded(parts, rng, _turn(rng)))
            assert found == pytest.approx([-1000.0] + [1000.0] * (len(parts) - 1), rel=1e-4), (case, k)


@pytest.mark.parametrize("widths", [(0.9, 4.6), (0.5, 1.5), (2.0, 60.0)])
def test_two_thin_wedges_point_to_point(widths: tuple[float, float]) -> None:
    """Two wedges with one common edge, on opposite sides of it: round the edge they look like two bodies of nearly 180
    degrees that touch in a curved face. The rest of each wedge tells."""
    rng = np.random.default_rng(1)
    for _ in range(6):
        parts = [_wedge(0.0, widths[0]), _wedge(180.0, 180.0 + widths[1])]
        found = _volumes(_welded(parts, rng, _turn(rng)))
        assert found == pytest.approx(sorted(map(_enclosed, parts)), rel=1e-3)


def _revolved(profile: list[tuple[float, float]]) -> Part:
    """The points (r, z) of a section, counter-clockwise, in 24 steps round the z axis."""
    n, first = 24, []
    verts: list[tuple[float, float, float]] = []
    for r, z in profile:
        first.append(len(verts))
        verts += [(r * np.cos(x), r * np.sin(x), z) for x in 2 * np.pi * np.arange(n) / n] if r else [(0.0, 0.0, z)]
    tris = []
    for i, p in enumerate(profile):
        j = (i + 1) % len(profile)
        for k in range(n):
            a, b = first[i], first[j]
            m = (k + 1) % n
            if p[0] and profile[j][0]:
                tris += [(a + k, a + m, b + m), (a + k, b + m, b + k)]
            elif p[0]:
                tris.append((a + k, a + m, b))
            elif profile[j][0]:
                tris.append((a, b + m, b + k))
    return np.array(verts, float), np.array(tris)


def _arc(steps: int, way: int) -> list[tuple[float, float]]:
    """A quarter of a circle of radius 8 from the equator to the pole above (way 1) or below (-1)."""
    points = [(8 * np.cos(x), way * 8 * np.sin(x)) for x in np.linspace(0, np.pi / 2, steps + 1)]
    return [*points[:-1], (0.0, way * 8.0)]


def _round_parts(room: int, ball: int) -> dict[str, list[Part]]:
    """A round block of radius 15 and height 30 with a ball-shaped room in its middle, and what fills it. The faces that touch
    have so many steps from the equator to the pole; the corners on the equator are the same."""
    top, bottom = [(15.0, 0.0), (15.0, 15.0), (0.0, 15.0)], [(0.0, -15.0), (15.0, -15.0), (15.0, 0.0)]
    halves = [
        _revolved([(8.0, 0.0), *top, *_arc(room, 1)[:0:-1]]),
        _revolved([(8.0, 0.0), *_arc(room, -1)[1:], *bottom]),
    ]
    half_balls = [
        _revolved([(0.0, 0.0), *_arc(ball, 1)]),
        _revolved([*_arc(ball, -1)[::-1], (0.0, 0.0)]),
    ]
    whole = _revolved([*_arc(ball, -1)[::-1], *_arc(ball, 1)[1:]])
    hollow = [_revolved([*bottom, *top[1:]]), _inside_out(_revolved([*_arc(room, -1)[::-1], *_arc(room, 1)[1:]]))]
    return {
        "a block in halves with a ball between them": [*halves, whole],
        "a ball in halves in a closed room": [*hollow, *half_balls],
        "a block and a ball in halves": [*halves, *half_balls],
        "a ball in halves": half_balls,
        "a ball in halves in the material": [_revolved([*bottom, *top[1:]]), *half_balls],
    }


@pytest.mark.parametrize("steps", [(5, 9), (7, 12), (17, 30), (12, 7), (30, 17)], ids=lambda x: f"{x[0]} to {x[1]}")
@pytest.mark.parametrize("case", _round_parts(1, 2))
def test_bodies_that_touch_in_a_curved_face_stay_apart(case: str, steps: tuple[int, int]) -> None:
    """The same face of two bodies has other corners in each, so at the edges that they have in common one of them begins some
    degrees before or behind the place where the other one ends. The thin wedge between them is no body."""
    parts = _round_parts(*steps)[case]
    for seed in range(8):
        rng = np.random.default_rng(seed)
        turn = _turn(rng) if seed % 2 else np.eye(3)
        for one in (parts, [_inside_out(part) for part in parts]) if seed < 4 else (parts,):
            found = _volumes(_welded(one, rng, turn, decimals=5 if seed % 4 == 3 else None))
            assert found == pytest.approx(sorted(map(_enclosed, one)), rel=1e-4), seed


@pytest.mark.parametrize("steps", [(5, 9), (7, 12), (12, 7)], ids=lambda x: f"{x[0]} to {x[1]}")
def test_a_round_body_inside_out_among_others(steps: tuple[int, int]) -> None:
    """Its curved face and that of the body beside it now look the same way, a few degrees apart, so either may belong to
    either body: they are the same but for their facets, 4 % of the volume at most. The number of bodies is right, and each
    has its sense."""
    for case, parts in _round_parts(*steps).items():
        if "closed room" in case:
            continue
        for k in range(len(parts)):
            one = [_inside_out(part) if i == k else part for i, part in enumerate(parts)]
            for seed in range(4):
                rng = np.random.default_rng(seed)
                found = _volumes(_welded(one, rng, _turn(rng) if seed % 2 else np.eye(3)))
                assert found == pytest.approx(sorted(map(_enclosed, one)), rel=0.04), (case, k, seed)


def _relief(steps: int, high: float, rng: np.random.Generator, *, rough: bool = False) -> list[Part]:
    """Two blocks that meet in one height map of some waves, so many mm long and wide, with a corner at each mm: the quads of
    that face are cut along one diagonal in the lower block and along the other one in the upper block. rough: the heights
    are chance, and so is the diagonal of each quad in either block."""
    grid = np.arange(steps + 1.0)
    x, y = (a.reshape(-1) for a in np.meshgrid(grid, grid, indexing="ij"))
    inside = np.minimum(1.0, np.minimum.reduce([x, steps - x, y, steps - y]) / 3.0)  # 0 at the rim, which is level
    z = high * inside * np.sin(x / 2.0 + rng.uniform(0, 6)) * np.cos(y / 2.5 + rng.uniform(0, 6))
    first = np.tile([[True], [False]], steps**2)
    if rough:
        z, first = high * rng.uniform(-1, 1, len(x)) * (inside > 0), rng.random((2, steps**2)) < 0.5
    at = np.arange(len(x)).reshape(steps + 1, steps + 1)
    a, b, c, d = (at[i, j].reshape(-1) for i in (slice(-1), slice(1, None)) for j in (slice(-1), slice(1, None)))
    one, other = (np.column_stack(quad).reshape(-1, 2, 3) for quad in ((a, c, d, a, d, b), (a, c, b, c, d, b)))
    rim = np.concatenate([at[:-1, 0], at[-1, :-1], at[:0:-1, -1], at[0, :0:-1]])
    foot, middle = len(x) + np.arange(len(rim)), np.full(len(rim), len(x) + len(rim))
    walls = [
        (np.roll(rim, -1), rim, foot),
        (np.roll(rim, -1), foot, np.roll(foot, -1)),
        (np.roll(foot, -1), foot, middle),
    ]
    parts = []
    for level, way in zip((-10.0, 10.0), first):
        verts = np.vstack([np.column_stack([x, y, z]), np.column_stack([x, y, 0 * z + level])[rim]])
        face = np.where(way[:, None, None], one, other).reshape(-1, 3)
        tris = np.vstack([face, *(np.column_stack(t) for t in walls)])
        parts.append((np.vstack([verts, [[steps / 2, steps / 2, level]]]), tris if level < 0 else tris[:, ::-1]))
    return parts


@pytest.mark.parametrize("high", [0.2, 1.0, 3.0])
@pytest.mark.parametrize("face", [(10, False), (30, False), (6, True)], ids=["10 mm", "30 mm", "rough"])
def test_blocks_that_meet_in_a_relief_stay_apart(face: tuple[int, bool], high: float) -> None:
    """All corners of the common face are the same, so each of its edges is there four times, and at most of them no pair is
    certain: the facets of the two blocks miss each other by up to 45 degrees, in a rough face by more. But each quad of the
    one lies on a quad of the other with the same rim, and where there is hardly any air between them they are two bodies."""
    for seed in range(4):
        rng = np.random.default_rng(seed)
        parts = _relief(face[0], high, rng, rough=face[1])
        for one in (parts, [_inside_out(part) for part in parts]):
            found = _volumes(_welded(one, rng, _turn(rng)))
            assert found == pytest.approx(sorted(map(_enclosed, one)), rel=1e-4), seed


def test_flat_tetrahedra_among_others_are_bodies() -> None:
    """Random points joined to tetrahedra, some of them left out: up to ten bodies meet at an edge, and some are so flat that
    their upper and their lower side have the same rim and hardly any material between them. They are bodies all the same."""
    from scipy.spatial import Delaunay

    for seed in range(60):
        rng = np.random.default_rng(seed)
        points = rng.uniform(0, 30, (int(rng.integers(6, 14)), 3))
        cells = [
            (points[cell], np.array([(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)]))
            for cell in Delaunay(points).simplices
        ]
        parts = [cell if _enclosed(cell) > 0 else _inside_out(cell) for cell in cells if abs(_enclosed(cell)) > 0.05]
        parts = [part for part in parts if rng.random() < 0.7]
        found = _volumes(_welded(parts, rng, _turn(rng)))
        assert found == pytest.approx(sorted(map(_enclosed, parts)), rel=1e-3), seed


def test_the_pieces_in_a_room_ten_metres_away() -> None:
    """A ball-shaped room and the four quarters that fill it, 10 m from the origin, where the last digit of a float32 is worth
    0.001 mm. The room in two halves with a whole ball in them would explain the same triangles as well but for that
    rounding, so it does not decide."""
    block, ball = manifold3d.Manifold.cube((30, 30, 14), True), manifold3d.Manifold.sphere(5.0, 64)
    quarters = [part for half in ball.split_by_plane((1, 0, 0), 0.0) for part in half.split_by_plane((0, 1, 0), 0.0)]
    parts = [_solid(block), _inside_out(_solid(ball)), *map(_solid, quarters)]
    for seed in range(20):
        rng = np.random.default_rng(seed)
        way = rng.normal(size=3)
        found = _volumes(_welded(parts, rng, _turn(rng), at=tuple(1e4 * way / np.linalg.norm(way))))
        assert found == pytest.approx(sorted(map(_enclosed, parts)), rel=1e-3), seed


def _box_with_middles(
    lo: tuple[float, ...], hi: tuple[float, ...], rng: np.random.Generator, share: float = 0.4
) -> tuple[Part, int]:
    """(a box with a corner in the middle of some edges, how many of its triangles have no area): each side is cut from any one
    of its corners, as some programs do."""
    corners = np.array([(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    verts, tris, middle = list(corners), [], {}
    for edge in sorted({tuple(sorted(p)) for q in quads for p in zip(q, (*q[1:], q[0]))}):
        if rng.random() < share:
            middle[edge] = len(verts)
            verts.append(corners[list(edge)].mean(axis=0))
    for q in quads:
        side = [x for p in zip(q, (*q[1:], q[0])) for x in (p[0], middle.get(tuple(sorted(p)))) if x is not None]
        k = int(rng.integers(len(side)))
        side = side[k:] + side[:k]
        tris += [(side[0], side[i], side[i + 1]) for i in range(1, len(side) - 1)]
    at, t = np.array(verts), np.array(tris)
    flat = np.linalg.norm(np.cross(at[t[:, 1]] - at[t[:, 0]], at[t[:, 2]] - at[t[:, 0]]), axis=1) < 1e-12
    return (np.asarray(lo, float) + at * np.subtract(hi, lo), t), int(flat.sum())


@pytest.mark.parametrize("numbers", ["as drawn", "float32", "four decimals"])
@pytest.mark.parametrize("case", ["face to face", "a common edge", "eight cubes round a corner", "a chequered block"])
def test_triangles_without_area_do_not_tie_bodies(case: str, numbers: str) -> None:
    """A corner in the middle of an edge makes triangles without area, whose direction round that edge is chance. They go
    with the body whose triangles lie on both sides of them, also where rounding gives them a little area."""
    rng = np.random.default_rng(len(case))
    seen = 0
    for _ in range(25):
        boxes = [_box_with_middles(lo, hi, rng) for lo, hi in TOUCHING[case][0]]
        seen += sum(flat for _, flat in boxes)
        turn = np.eye(3) if numbers == "as drawn" else _turn(rng)
        welded = _welded([part for part, _ in boxes], rng, turn, decimals=4 if numbers == "four decimals" else None)
        assert _volumes(welded) == pytest.approx([1000.0] * len(boxes), rel=1e-3)
    assert seen > 25


# (cubes, seed): scenes that are read wrong when one or the other piece of evidence is left out
HARD = [(8, seed) for seed in (2, 5, 11, 12, 14, 17, 20, 22, 29, 32, 37, 38, 41, 46, 50, 53, 59)]
HARD_IN_DECIMALS = [(4, 1047), (4, 1137), (4, 2003), (4, 2037), (4, 2268), (4, 2270)]
HARD_IN_DECIMALS += [(8, 1060), (8, 1062), (8, 1068), (8, 1074), (8, 1090), (8, 1104)]


@pytest.mark.parametrize(("cubes", "seed"), HARD)
def test_cubes_with_flat_triangles_some_inside_out(cubes: int, seed: int) -> None:
    """Eight cubes round a corner, with corners in the middle of edges and none, a few or many of them inside out."""
    rng = np.random.default_rng(seed)
    parts = [_box_with_middles(lo, hi, rng)[0] for lo, hi in TOUCHING["eight cubes round a corner"][0]]
    turned = rng.random(cubes) < (0.0, 0.15, 0.4)[seed % 3]
    parts = [_inside_out(part) if way else part for part, way in zip(parts, turned)]
    decimals = (None, 3, 5)[seed % 3] if seed % 2 else None
    found = _volumes(_welded(parts, np.random.default_rng(1), _turn(np.random.default_rng(1)), decimals=decimals))
    assert found == pytest.approx(np.sort(np.where(turned, -1000.0, 1000.0)), rel=2e-3)


@pytest.mark.parametrize(("cubes", "seed"), HARD_IN_DECIMALS)
def test_flat_triangles_in_numbers_with_few_decimals(cubes: int, seed: int) -> None:
    """The same in numbers with 3 to 5 decimals, as in a text file: what had no area has a little one now, and looks anywhere.
    In every third scene one cube is inside out."""
    rng = np.random.default_rng(seed)
    boxes = [box for box in TOUCHING["eight cubes round a corner"][0] if cubes == 8 or box[0][2] == 0]
    parts = [_box_with_middles(lo, hi, rng)[0] for lo, hi in boxes]
    turned = int(rng.integers(cubes)) if seed % 3 == 0 else -1
    parts = [_inside_out(part) if k == turned else part for k, part in enumerate(parts)]
    found = _volumes(_welded(parts, np.random.default_rng(1), _turn(np.random.default_rng(1)), decimals=3 + seed % 3))
    assert found == pytest.approx(sorted(-1000.0 if k == turned else 1000.0 for k in range(cubes)), rel=2e-3)


@pytest.mark.parametrize("form", ["ball", "can"])
def test_a_hollow_body_in_halves_one_of_them_inside_out(form: str) -> None:
    """Half a part and its copy, mirrored by its coordinates: the outer and the inner wall of each half hang together only by
    the common rim, which is there twice now and looks the same way. One and the same of its two copies goes with both."""
    for n in (12, 16, 24):
        if form == "ball":
            body = manifold3d.Manifold.sphere(8.0, n) - manifold3d.Manifold.sphere(5.0, n)
        else:
            body = manifold3d.Manifold.cylinder(12, 8, 6, n, True) - manifold3d.Manifold.cylinder(8, 5, 4, n, True)
        for normal, off in (((1, 0, 0), 0.0), ((0, 1, 0), 0.3), ((0, 0, 1), 0.0), ((0.3, -0.5, 0.8), 0.3)):
            length = float(np.linalg.norm(normal))
            halves = [_solid(half) for half in body.split_by_plane(tuple(x / length for x in normal), off)]
            for k in (0, 1):
                parts = [_inside_out(half) if i == k else half for i, half in enumerate(halves)]
                rng = np.random.default_rng(k)
                assert _volumes(_welded(parts, rng, _turn(rng))) == pytest.approx(
                    sorted(map(_enclosed, parts)), rel=2e-3
                ), (n, normal, k)


def _wedge(begin: float, end: float) -> Part:
    """A piece of a cake between two angles in degrees, 10 mm long and high."""
    x, y = 10 * np.cos(np.radians([begin, end])), 10 * np.sin(np.radians([begin, end]))
    v = np.array([(0, 0, 0), (x[0], y[0], 0), (x[1], y[1], 0)], float)
    t = [(0, 2, 1), (3, 4, 5), (0, 1, 4), (0, 4, 3), (1, 2, 5), (1, 5, 4), (2, 0, 3), (2, 3, 5)]
    return np.vstack([v, v + [0, 0, 10]]), np.array(t)


def test_thin_pieces_of_a_cake_stay_apart() -> None:
    """Wedges round one common edge, some of only half a degree to 5 degrees, some places empty: the thin ones are bodies as
    well, since all faces that touch lie exactly on each other, and what hangs together tells where nothing touches."""
    for seed in range(60):
        rng = np.random.default_rng(seed)
        width = np.where(rng.random(7) < 0.5, rng.uniform(0.5, 5, 7), rng.uniform(20, 60, 7))
        width = np.append(width, 360 - width.sum() if width.sum() > 200 else 90.0)
        ends = np.concatenate([[0], np.cumsum(width)])
        pieces = [_wedge(a, b) for a, b in pairwise(ends) if rng.random() < 0.7 and b - a < 170]
        if len(pieces) > 1:
            found = _volumes(_welded(pieces, rng, _turn(rng)))
            assert found == pytest.approx(sorted(map(_enclosed, pieces)), rel=1e-3), seed


def test_a_ball_cut_by_the_mesh_kernel_comes_apart() -> None:
    """A ball with a room, cut by planes in the mesh kernel: both sides of a cut have the same corners, and along it there are
    needles of every size, some with a base of a hundred-thousandth of a millimetre."""
    ball = manifold3d.Manifold.sphere(8.0, 90) - manifold3d.Manifold.sphere(5.0, 90)
    for seed in range(16):
        rng = np.random.default_rng(seed)
        pieces = [ball]
        for _ in range(3):
            way = rng.normal(size=3)
            cuts = [p.split_by_plane(tuple(way / np.linalg.norm(way)), rng.uniform(-2, 2)) for p in pieces]
            pieces = [part for cut in cuts for whole in cut for part in whole.decompose() if part.volume() > 1e-3]
        parts = [_solid(p) for p in pieces]
        assert _volumes(_welded(parts, rng, _turn(rng))) == pytest.approx(sorted(map(_enclosed, parts)), abs=1e-3), seed


def test_the_same_scan_twice() -> None:
    """Every edge of a mesh of 20000 triangles that is there twice is used four times: two shells of the same volume, and
    that takes no time."""
    import time

    ball = _solid(manifold3d.Manifold.sphere(20.0, 200))
    part = _welded([ball, ball], np.random.default_rng(3), np.eye(3))
    start = time.perf_counter()
    one, other = _volumes(part)
    assert time.perf_counter() - start < 10
    assert one == pytest.approx(other, rel=1e-6) and one == pytest.approx(
        manifold3d.Manifold.sphere(20.0, 200).volume(), rel=1e-5
    )


def test_a_body_that_touches_itself_stays_one() -> None:
    """Two cubes with a common edge on a base plate: one body whose surface meets itself in that edge."""
    cubes = [manifold3d.Manifold.cube((10, 10, 10)).translate((10.0 * k, 10.0 * k, 0.0)) for k in (0, 1)]
    base = manifold3d.Manifold.cube((20, 20, 5)).translate((0.0, 0.0, -5.0))
    part = _solid(manifold3d.Manifold.batch_boolean([*cubes, base], manifold3d.OpType.Add))
    for seed in range(4):
        assert _volumes(_welded([part], np.random.default_rng(seed), np.eye(3))) == pytest.approx([4000.0])


@pytest.mark.parametrize("where", ["on the block", "beside the block", "through the block"])
def test_a_sheet_folded_onto_itself_goes(where: str) -> None:
    """Triangles that lie on each other and face opposite ways are no body: a fin on an edge of the block, a loose sheet of 32
    triangles, a wall that divides the block and is no part of it on either side."""
    rng = np.random.default_rng(1)
    block = _box((0, 0, 0), (10, 10, 10), rng)
    if where == "on the block":
        verts = np.array([(10, 10, 0), (10, 10, 10), (17, 17, 5)], float)
        tris = np.array([(0, 1, 2)])
    else:
        at = np.arange(5) * 2.0 + 1.0
        verts = np.array([(x, y, 5.0) for y in at for x in at]) + (
            [20, 0, 0] if where == "beside the block" else [0, 0, 0]
        )
        tris = np.array(
            [t for j in range(4) for k in range(5 * j, 5 * j + 4) for t in ((k, k + 1, k + 6), (k, k + 6, k + 5))]
        )
    sheet = verts, np.vstack([tris, tris[:, ::-1]])
    for seed in range(4):
        assert _volumes(_welded([block, sheet], np.random.default_rng(seed), np.eye(3))) == pytest.approx([1000.0])


def test_corners_keep_their_colour_and_label() -> None:
    """Two cubes face to face, red and blue at their corners: after welding by position both have their own corners, with the
    colour and the label that each triangle had."""
    rng = np.random.default_rng(2)
    a, b = _box((0, 0, 0), (10, 10, 10), rng), _box((10, 0, 0), (20, 10, 10), rng)
    verts, index = np.unique(np.vstack([a[0], b[0]]), axis=0, return_inverse=True)
    order = rng.permutation(24)
    tris = index.reshape(-1)[np.vstack([a[1], b[1] + 8])][order]
    label = np.repeat([1, 2], 12)[order]
    colour = np.where(np.repeat(label, 3)[:, None] == 1, [[1.0, 0, 0, 1]], [[0.0, 0, 1, 1]])
    mesh = SurfaceModel(verts=verts, tris=tris, labels=label, attrs={"color": colour}).to_mesh()
    assert mesh.bodies() == 2 and mesh.volume_mm3() == pytest.approx(2000)
    for body, wanted in zip(mesh.decompose(), ((1, [1, 0, 0, 1]), (2, [0, 0, 1, 1]))):
        at, t, labels = body.prop_arrays()
        assert set(labels.tolist()) == {wanted[0]} and np.allclose(at[t.reshape(-1), 3:], wanted[1])
