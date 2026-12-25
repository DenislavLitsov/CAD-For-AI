"""Where the surface of a model bends inwards, and how tightly: at a sharp inner corner a stress has no finite value, at
a hole or an inner fillet it depends on the radius. Both solvers ask the model, because voxels and coarse elements show
a corner in either case. The answer comes from the facets, so it holds for every kind of face."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

__all__ = ["Bends"]

_FOLD = math.radians(31)  # facets that turn more meet in a corner: a hole of 12 facets is still round
_EDGE = math.radians(20)  # the same for an edge between flat faces, which belongs to no round
_FLAT = math.radians(0.02)  # facets that turn less are one flat piece
_FLAT_32 = math.radians(0.3)  # the same with the rounding of 32 bit coordinates (STL files)
# A radius is the way over the change of direction. It takes several facets: near the pole of a ball or in a cut cylinder
# single ones are micrometres wide and lie askew, some even fold outwards.
_ARC = 0.5  # change of direction that gives a radius
_LEAST = 0.2  # a flatter hollow between long flat pieces is read as a whole, down to this one
_BACK = 0.26  # a hollow ends where its direction turns back by more than this
_STEPS = 300  # facets that a cut follows at most


class Bends:
    """The edges between the facets of a mesh model and the angle by which the surface turns there, positive inwards."""

    def __init__(self, mesh: Any) -> None:
        verts, tris, _ = mesh.arrays()
        self.mesh = mesh
        self.corners = np.asarray(verts, dtype=np.float64)[tris]
        side = np.roll(self.corners, -1, axis=1) - self.corners
        normal = np.cross(side[:, 0], side[:, 1])
        normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-300)[:, None]
        # Side s of facet f has the number 3 f + s and joins its corners s and s + 1. Two sides are one edge.
        ends = np.sort(np.stack([tris, np.roll(tris, -1, axis=1)], axis=2).reshape(-1, 2).astype(np.int64), axis=1)
        order = np.lexsort(ends.T)
        twin = np.flatnonzero((ends[order[1:]] == ends[order[:-1]]).all(axis=1))
        self.one, self.two = order[twin], order[twin + 1]
        a, b = self.one // 3, self.two // 3
        self.start = self.corners[a, self.one % 3]
        along = side[a, self.one % 3]
        self.length = np.maximum(np.linalg.norm(along, axis=1), 1e-300)
        self.along = along / self.length[:, None]
        beside = self.corners[b, (self.two + 2) % 3]  # the corner of the second facet that is not on the edge
        self.turn = np.arccos(np.clip(np.einsum("ij,ij->i", normal[a], normal[b]), -1.0, 1.0))
        self.turn *= np.sign(np.einsum("ij,ij->i", beside - self.start, normal[a]))
        self.flat = _FLAT_32 if np.array_equal(verts, np.asarray(verts, dtype=np.float32)) else _FLAT
        self.across, self.turned = np.full(3 * len(tris), -1), np.zeros(3 * len(tris))
        self.across[self.one], self.across[self.two] = self.two, self.one
        self.turned[self.one] = self.turned[self.two] = self.turn

    def at(self, point_mm: np.ndarray, touch_mm: float) -> tuple[float, bool]:
        """(radius of the tightest hollow of the surface at a point, infinite where it is flat or bulges; True when two
        faces meet within touch_mm in an inner corner of more than 20 degrees)."""
        point = np.asarray(point_mm, dtype=np.float64)
        foot = np.clip(np.einsum("ij,ij->i", point - self.start, self.along), 0.0, self.length)
        gap = np.linalg.norm(self.start + foot[:, None] * self.along - point, axis=1)
        corner = bool(((self.turn > _FOLD) & (gap <= touch_mm)).any())
        radius = math.inf
        bends = np.flatnonzero((self.turn > self.flat) & (self.turn <= _FOLD))
        for i in bends[np.argsort(gap[bends])[:12]]:
            origin = self.start[i] + np.clip(foot[i], 0.05 * self.length[i], 0.95 * self.length[i]) * self.along[i]
            (back, left), (ahead, right) = (self._follow(int(side[i]), origin, i) for side in (self.one, self.two))
            if gap[i] > touch_mm + min(back[1], ahead[1]):
                continue
            # One or two edges between flat faces are no round (this one is in both lists). They have no radius.
            if (left > 0).sum() + (right > 0).sum() < 4:
                corner = corner or bool(self.turn[i] > _EDGE and gap[i] <= touch_mm)
                continue
            # From each bend before this one to each behind it: the way, the change of direction from middle to middle, how
            # many bends that are, and the shorter of the flat pieces beside them.
            way = back[:-1, None] + ahead[:-1]
            flat = np.minimum(np.diff(back)[:, None], np.diff(ahead))
            count = 1 + np.add.outer(np.arange(len(left)), np.arange(len(right)))
            left, right = (np.cumsum(turns) - (turns + turns[0]) / 2 for turns in (left, right))
            turned = left[:, None] + right
            enough = (turned >= min(_ARC, turned.max()) - 1e-9) | ((count >= 4) & (flat > 2 * way))
            enough &= turned >= _LEAST
            radius = min(radius, (way[enough] / turned[enough]).min(initial=math.inf))
        return float(radius), corner

    def meets(self, index: Any, point_mm: np.ndarray, reach_mm: float, gap_mm: float) -> bool:
        """True when pieces of the surface that are not connected near a point meet within reach_mm of it in an inner
        corner of more than 20 degrees. Two bodies that touch or overlap share no edge there, so the samples of the
        surface (`index`, lib/fe/loads.py) are compared: at most gap_mm apart, with nothing but air between them."""
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components
        from scipy.spatial import cKDTree

        near = np.asarray(index.tree.query_ball_point(np.asarray(point_mm, dtype=np.float64), reach_mm), dtype=np.int64)
        facets, own = np.unique(index.facets[near], return_inverse=True)
        number = np.full(len(self.corners), -1)
        number[facets] = np.arange(len(facets))
        edges = np.stack([number[self.one // 3], number[self.two // 3]])
        edges = edges[:, (edges >= 0).all(axis=0)]
        graph = coo_matrix((np.ones(edges.shape[1]), edges), shape=(len(facets),) * 2)
        pieces, piece = connected_components(graph, directed=False)
        if pieces < 2:
            return False
        points, normals, piece = index.points[near], index.normals[near], piece[own]
        # One sample for each small cell and direction: between narrow facets they lie so close that their pairs would
        # fill the memory.
        cells = np.column_stack([np.round(4 * points / gap_mm), np.round(4 * normals), piece]).astype(np.int64)
        few = np.unique(cells, axis=0, return_index=True)[1]
        points, normals, piece = points[few], normals[few], piece[few]
        a, b = cKDTree(points).query_pairs(gap_mm, output_type="ndarray").T
        way, least = points[b] - points[a], 0.05 * gap_mm  # each rises that far in front of the other
        inner = (
            (piece[a] != piece[b])
            & (np.einsum("ij,ij->i", normals[a], normals[b]) < math.cos(_EDGE))
            & (np.einsum("ij,ij->i", way, normals[a]) > least)
            & (np.einsum("ij,ij->i", way, normals[b]) < -least)
        )
        # A corner that a third body fills is none.
        return bool((self.mesh.winding((points[a] + points[b])[inner] / 2) == 0).any())

    def _follow(self, side: int, origin: np.ndarray, edge: int) -> tuple[np.ndarray, np.ndarray]:
        """Follows the cut through `origin` square to an edge, over the facet with this side of it, as far as the hollow
        goes: (way from the edge to each bend and to the end, turn at each bend). The first bend is the edge itself."""
        (a, b, c), point = self.along[edge].tolist(), origin.tolist()
        level = a * point[0] + b * point[1] + c * point[2]
        way, direction, turns = 0.0, float(self.turn[edge]) / 2, [float(self.turn[edge])]
        ways, most = [way], direction
        for _ in range(_STEPS):
            corners = self.corners[side // 3].tolist()
            height = [a * x + b * y + c * z - level for x, y, z in corners]
            for s in ((side + 1) % 3, (side + 2) % 3):
                low, high = height[s], height[s - 2]
                if (low < 0) != (high < 0):
                    break
            else:
                break
            leaves = [x + low / (low - high) * (end - x) for x, end in zip(corners[s], corners[s - 2])]
            way += math.dist(point, leaves)
            here, point = side - side % 3 + s, leaves
            side, turn = int(self.across[here]), float(self.turned[here])
            if side < 0 or abs(turn) > _FOLD:
                break
            if abs(turn) > self.flat:
                turn *= abs(high - low) / math.dist(corners[s], corners[s - 2])  # as much of it as lies in the cut
                if direction + turn < most - _BACK or (direction - turns[-1] / 2 >= _ARC and len(turns) > 2):
                    break
                ways.append(way)
                turns.append(turn)
                direction += turn
                most = max(most, direction)
        return np.array([*ways, way]), np.array(turns)
