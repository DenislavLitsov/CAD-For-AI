"""Independent distance references and motion equivalence for the dense assembly path."""

from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.kin import sweep


def _vertices_and_faces(solid):
    mesh = solid.to_mesh64()
    return np.asarray(mesh.vert_properties[:, :3]), np.asarray(mesh.tri_verts)


def _brute_gap(left, right) -> float:
    """Exhaustive closest features on disjoint surfaces, without a spatial index or min_gap."""
    from trimesh.triangles import closest_point

    a, ia = _vertices_and_faces(left)
    b, ib = _vertices_and_faces(right)

    def vertex_face(vertices, faces):
        points = np.repeat(vertices, len(faces), axis=0)
        nearest = closest_point(np.tile(faces, (len(vertices), 1, 1)), points)
        return float(np.linalg.norm(points - nearest, axis=1).min())

    # If two triangle interiors are parallel or a closest feature is a vertex,
    # one of these two vertex-face queries attains the minimum.
    best = min(vertex_face(a, b[ib]), vertex_face(b, a[ia]))

    def edges(v, faces):
        ids = np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
        return v[np.unique(np.sort(ids, axis=1), axis=0)]

    e, f = edges(a, ia), edges(b, ib)
    for start, end in e:
        u = end - start
        # The remaining case is a shortest perpendicular between two segment interiors.
        v = f[:, 1] - f[:, 0]
        cross = np.cross(u, v)
        denom = np.einsum("ij,ij->i", cross, cross)
        delta = f[:, 0] - start
        sa = np.einsum("ij,ij->i", np.cross(delta, v), cross)
        sb = np.einsum("ij,ij->i", np.cross(delta, u), cross)
        inside = (sa > 0) & (sa < denom) & (sb > 0) & (sb < denom)
        if inside.any():
            d = np.abs(np.einsum("ij,ij->i", delta[inside], cross[inside])) / np.sqrt(denom[inside])
            best = min(best, float(d.min()))
    return best


def _measure(a, b, search):
    solids = {"a": a, "b": b}
    boxes = {k: np.asarray(m.bounding_box()).reshape(2, 3) for k, m in solids.items()}
    return sweep._measure(("a", "b"), solids, boxes, search)


@pytest.mark.parametrize("seed", range(8))
def test_growth_matches_all_feature_pairs(seed, monkeypatch):
    # Force the dense path on small test meshes where exhaustive comparison is feasible.
    monkeypatch.setattr(sweep, "_DENSE", 0)
    rng = np.random.default_rng(seed)
    left = m3d.Manifold.cylinder(3, 1.2, 0.6, 8, center=True).rotate(rng.uniform(-180, 180, 3))
    right = m3d.Manifold.cube((1, 3, 1.2), center=True).rotate(rng.uniform(-180, 180, 3))
    right = right.translate((4 + seed, -1.5, 0.2))
    expected = _brute_gap(left, right)
    for search in (1e-8, 0.01, expected, 2, 1e8):
        result = _measure(left, right, search)
        assert result.gap == pytest.approx(expected, abs=1e-8)
        assert result.overlap == 0


def test_cavity_touch_and_disconnected_containment(monkeypatch):
    monkeypatch.setattr(sweep, "_DENSE", 0)
    cube = m3d.Manifold.cube((2, 2, 2), center=True)
    shell = m3d.Manifold.cube((20, 20, 20), center=True) - m3d.Manifold.cube((16, 16, 16), center=True)
    inside_cavity = _measure(cube, shell, 0.001)
    assert inside_cavity.gap == pytest.approx(7)
    assert inside_cavity.overlap == 0
    contact = _measure(cube.translate((7, 0, 0)), shell, 100)
    assert contact.gap == contact.overlap == 0
    block = m3d.Manifold.cube((10, 10, 10), center=True)
    split = cube + cube.translate((40, 0, 0))
    assert _brute_gap(block, split) == pytest.approx(4)
    contained = _measure(block, split, 0.01)
    assert contained.gap == 0 and contained.overlap == pytest.approx(8)


def test_distant_parts_need_no_diagonal_search():
    class Probe:
        def __init__(self):
            self.radii = []

        def num_tri(self):
            return 50000

        def min_gap(self, other, radius):
            self.radii.append(radius)
            return min(radius, 50.03)

    a, b = Probe(), Probe()
    first = np.array([[0, 0, 0], [10, 10, 10]])
    result = sweep._measure(("a", "b"), {"a": a, "b": b}, {"a": first, "b": first + [60, 0, 0]}, 2.0)
    assert result.gap == 50.03
    assert max(a.radii) < 51


class _Context:
    def load(self, part, kind):
        assert kind == "mesh"
        return part

    def map(self, fn, items):
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(fn, items))

    def check_cancel(self):
        pass


def _rig():
    cube = m3d.Manifold.cube((1, 1, 1), center=True)
    solids = {
        "base": cube,
        "moving": cube.translate((2, 0, 0)),
        "far": m3d.Manifold.cylinder(1, 1, 1, 10, center=True).translate((30, 0, 0)),
        "boss": m3d.Manifold.cylinder(1, 0.2, 0.2, 12, center=True).translate((2, 2, 0)),
    }
    models = {k: MeshModel.from_manifold(v, feature=k) for k, v in solids.items()}
    return AsmModel(
        parts={k: PartRef(v.version_hash(), k) for k, v in models.items()},
        joints=(
            Joint("spin", "revolute", "base", "moving", (0, 0, 0)),
            Joint("travel", "prismatic", "base", "boss", (0, 0, 0), (1, 0, 0)),
        ),
    ).with_parts(models)


@pytest.mark.parametrize(
    "path",
    [
        [{"spin": -30}, {"spin": 60}, {"spin": 105}],
        [{"spin": 0, "travel": 20}, {"spin": 62, "travel": -1}, {"spin": 170, "travel": -8}],
    ],
)
def test_pruned_sweep_matches_full_sweep_and_replay(path, monkeypatch):
    asm = _rig()
    pairs = sweep.select_pairs(asm, "all")
    frames = sweep.keyframes(asm, None, None, None, path)
    bounds = sweep.motion_bounds(asm, pairs, frames)
    ctx = _Context()

    def run():
        scene = sweep.Scene(ctx, asm, pairs)
        samples = sweep.sample_motion(ctx, scene, frames, bounds, 12, True, 0.03)
        return scene, samples

    monkeypatch.setattr(sweep, "_DENSE", math.inf)
    _, reference = run()
    monkeypatch.setattr(sweep, "_DENSE", 0)
    scene, quick = run()
    assert [s.t for s in quick] == [s.t for s in reference]
    assert sweep.gap_bound(quick, bounds) == pytest.approx(sweep.gap_bound(reference, bounds), abs=1e-9)
    for a, b in zip(quick, reference):
        assert a.gap == pytest.approx(b.gap, abs=1e-9)
        assert a.overlap == pytest.approx(b.overlap, abs=1e-9)
        assert a.closest.pair == b.closest.pair
        assert all(x.gap <= y.gap + 1e-9 for x, y in zip(a.values, b.values))
    # A cached bound can never satisfy a caller requesting an exact report.
    for sample in (reference[0], reference[-1], reference[len(reference) // 2]):
        actual = scene.measure(sample.pose)
        assert [x.pair for x in actual] == pairs
        assert [x.gap for x in actual] == pytest.approx([y.gap for y in sample.values], abs=1e-9)
