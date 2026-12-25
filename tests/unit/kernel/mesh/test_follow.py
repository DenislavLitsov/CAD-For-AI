"""kernel.follow (section 2.6): which edge of a model became which edge of the next one, when several join the same faces."""

from __future__ import annotations

import math
import time

import manifold3d as m3
import numpy as np

from cad_for_ai.kernel import guards
from cad_for_ai.kernel.carry import carry
from cad_for_ai.kernel.follow import _lie_on
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.select import select
from cad_for_ai.lib.meshops.pattern import matrix


def _arc(r: float, a0: float, a1: float, centre: tuple[float, float] = (0, 0), n: int = 40) -> np.ndarray:
    a = np.radians(np.linspace(a0, a1, n))
    return np.column_stack([centre[0] + r * np.cos(a), centre[1] + r * np.sin(a), 0 * a])


def test_lines_are_told_apart_by_the_gap_between_them() -> None:
    """Two lines 100 mm long, 0.5 mm apart, are two lines. A line that covers one of them and goes on along a third is
    made of these two; one that lies halfway between two of them cannot be told."""
    old = {n: np.array([[x, y, 0.0], [x + 100, y, 0]]) for n, x, y in (("a", 0, 0), ("b", 0, 0.5), ("c", 100, 0))}
    new = {
        "on a": np.array([[0, 0.01, 0], [100, 0.01, 0]]),
        "on b": np.array([[30, 0.49, 0], [80, 0.49, 0]]),
        "on a and c": np.array([[0, 0, 0], [60.0, 0, 0], [200, 0, 0]]),
        "between": np.array([[0, 0.25, 0], [100, 0.25, 0]]),
    }
    on = {n: names for n, (names, _) in _lie_on(new, old, 1e-4).items()}
    assert on == {"on a": {"a"}, "on b": {"b"}, "on a and c": {"a", "c"}, "between": set()}


def test_a_rim_is_made_of_all_its_arcs_however_short() -> None:
    """A circle that was drawn in three arcs, of 200, 158 and 2 degrees, and is in one piece now, as a polygon with
    longer sides."""
    ends = {"long": (0, 200), "middle": (200, 358), "short": (358, 360)}
    arcs = {n: _arc(10, a0, a1) for n, (a0, a1) in ends.items()}
    ((names, off),) = _lie_on({"rim": _arc(10, 0, 360, n=73)}, arcs, 1e-5).values()
    assert names == set(arcs) and off < 0.02


def test_edges_that_end_in_the_same_points_are_told_apart() -> None:
    """A round bore through a round bar can meet it in two arcs with common ends. Turned by any angle, the ends coincide only
    but for rounding, and that says nothing about which arc is which."""
    arcs = {"left": _arc(10, 30, 150, (0, -5)), "right": _arc(10, 330, 210, (0, 5))}
    arcs["left"][[0, -1]] = arcs["right"][[0, -1]]
    rng = np.random.default_rng(3)
    for _ in range(200):
        m = matrix(rotate_deg=tuple(rng.uniform(-180, 180, 3)), translate_mm=tuple(rng.uniform(-90, 90, 3)))
        turned = {n: line @ m[:3, :3].T + m[:3, 3] for n, line in arcs.items()}
        point_by_point = {n: np.array([m[:3, :3] @ p + m[:3, 3] for p in line]) for n, line in arcs.items()}
        on = _lie_on(point_by_point, turned, 1e-5)
        assert {n: names for n, (names, _) in on.items()} == {"left": {"left"}, "right": {"right"}}


def test_a_rim_among_hundreds_is_found_quickly() -> None:
    """A plate with 400 holes whose walls are one face: 802 edges join the walls with the top and the bottom. A tag on one rim
    stays on it when the plate is turned. This took minutes when each edge was compared with every other one; now it is about a
    second."""
    n = 20
    spots = [(10 * i - 95, 10 * j - 95) for i in range(n) for j in range(n)]
    pins = [m3.Manifold.cylinder(20, 3, 3, 16, True).translate((*at, 0)) for at in spots]
    plate = m3.Manifold.cube((200, 200, 6), True) - m3.Manifold.batch_boolean(pins, m3.OpType.Add)
    model = MeshModel.from_manifold(plate, feature="sieve", roles_by_normal=True)
    rims = {name for name in model.edge_names() if "~~" in name}
    assert len(rims) >= 2 * len(spots)
    (rim,) = select(model, "edge(near=(-32, -35, 3))").names
    model = model.evolve(tags={"rim": rim})
    turn = matrix(rotate_deg=(0, 0, 37))
    start = time.perf_counter()
    turned = carry([model], model.transform(turn), op="model.transform")
    assert time.perf_counter() - start < 30
    (name,) = select(turned, "rim", one=False).names
    line = turned.edge_names()[name]
    centre = turn[:3, :3] @ (-35, -35, 3)
    assert np.allclose(np.linalg.norm(line - centre, axis=1), 3, atol=1e-9)
    assert math.isclose(line[:, 2].min(), 3) and turned.tags["rim"] == name


def _fine_block(cells: int) -> MeshModel:
    """A 40 x 20 x 10 block whose sides are divided into cells x cells squares."""
    block = m3.Manifold.cube((40, 20, 10), True).refine(cells)
    model = MeshModel.from_manifold(block, feature="box", roles_by_normal=True)
    return model.evolve(tags={"crown": "vertices(max=z)"})


def test_many_corners_of_a_mesh_are_followed_together() -> None:
    """The 121 corners in the top of a finely meshed block. After a move the rule still says them; after a quarter turn about
    x no rule does, and the tag has their places: all of them are where the top is now, at y -5. With 10,201 corners the
    list would be longer than the rest of the model's records: the tag is lost with a warning that says why. Both take
    a moment, not minutes."""
    block = _fine_block(10)
    moved = carry([block], block.translate((3, 0, 1)), op="model.transform")
    assert moved.tags["crown"] == "vertices(max=z)"
    turned = carry([block], block.transform(matrix(rotate_deg=(90, 0, 0))), op="model.transform")
    corners = turned.arrays()[0][list(select(turned, "crown", one=False).ids)]
    assert len(corners) == 11 * 11 and np.allclose(corners[:, 1], -5) and np.ptp(corners[:, 2]) == 20
    fine = _fine_block(100)
    start = time.perf_counter()
    assert carry([fine], fine.translate((3, 0, 1)), op="model.transform").tags["crown"] == "vertices(max=z)"
    with guards.collect_warnings() as warned:
        turned = carry([fine], fine.transform(matrix(rotate_deg=(90, 0, 0))), op="model.transform")
    assert time.perf_counter() - start < 30 and not turned.tags
    why = "no rule picks them any more, and 10201 places are too many to store"
    assert [w["msg"] for w in warned] == [f"model.transform: tag crown lost: {why}"]
