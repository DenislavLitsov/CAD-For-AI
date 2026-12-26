"""Exact polyhedral CSG for modest meshes.

Points use homogeneous integers (X,Y,Z,W), with W positive. Every finite binary64
input is represented exactly. Signed plane tests, clipping, and oriented volume
use integers until the final division. The persisted triangle mesh uses doubles.

Rounding is dealt with in three places. Before the partition, corners that a turn or an
earlier operation has moved off the planes of their faces by the last digit are put back
onto them, so that flat faces are flat, flush faces are flush, and a corner that touches a
face does not stick out behind it. During the partition, a face that is no wider than such
an error does not decide about the space round it. After it, the corners of the result are
rounded once, openings of that width are closed, and the mesh is simplified and checked.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from fractions import Fraction
from itertools import combinations, count, pairwise
from typing import TYPE_CHECKING, NamedTuple

from cad_for_ai.core.errors import CadError

if TYPE_CHECKING:
    import numpy as np
    from manifold3d import Manifold

    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable

Point = tuple[int, int, int, int]
Plane = tuple[int, int, int, int]
Line = tuple[int, int, int, int, int, int]
Edge = tuple[Point, Point]
Face = tuple[Plane, int]  # with its label
_MAX_TRIANGLES = 8192
_MAX_WORK = 6_000_000
_MAX_FRAGMENTS = 120_000
_FLUSH = 1e-11  # x the largest coordinate: how far rounding moves corners (an operation: 1e-15, 12 digits: 5e-12)
_SMALL = 1e-9  # x the size of the result: corners closer than this are one
_CRUMB = 1e-5  # x the largest coordinate: a face narrower than this may be there by rounding only (STL: 6e-8)
_FILM = 1e-7  # x the size of the smaller operand: when what is left is that thin and no mesh holds it, nothing is left
_BITS = 256  # of the fractions in the sum of the volume
_REDUCE = "use mesh.decimate on a copy or use mesh.boolean for a floating-point result"
_NONE = "check the overlap and operation"
_NO_MESH = "no mesh of floating-point numbers holds the result"
_MOVE = "move one part by 0.000001 mm or more and repeat, or use mesh.boolean (check.solid may reject its mesh as well)"
_REPAIR = "repair it with mesh.repair"
_DROP = "take it out with mesh.bodies action=drop_small (mesh.repair leaves it as it is)"
_CROSSED = (
    "change the part there (mesh.repair does not help) or use mesh.boolean, which counts twice what overlaps in it"
)
# Which pieces of the faces of a and of b bound the result: those inside the other solid (True) or outside it (False),
# judged in front of the piece (1) or behind it (-1). The two sides differ only where the piece lies flush in a face of
# the other solid, and there
#
#               both look the same way      they look at each other
#   union       one is left, that of a      none, the solids join
#   cut         none                        that of a
#   intersect   one is left, that of a      none, the solids only touch
#
# One side of a piece of a says which it is. A piece of b has to be kept on both sides, so it never doubles one of a.
_KEPT = {
    "union": ((False, (1,)), (False, (1, -1))),
    "cut": ((False, (-1,)), (True, (1, -1))),
    "intersect": ((True, (-1,)), (True, (1, -1))),
}


class Polygon(NamedTuple):
    vertices: list[Point]
    plane: Plane
    label: int  # of its face in the result


def _point(x: float, y: float, z: float) -> Point:
    a, b = x.as_integer_ratio()
    c, d = y.as_integer_ratio()
    e, f = z.as_integer_ratio()
    w = max(b, d, f)  # all denominators are powers of two
    return a * (w // b), c * (w // d), e * (w // f), w


def _direction(a: Point, b: Point) -> tuple[int, int, int]:
    return b[0] * a[3] - a[0] * b[3], b[1] * a[3] - a[1] * b[3], b[2] * a[3] - a[2] * b[3]


def _plane(a: Point, b: Point, c: Point) -> Plane | None:
    i, j, k = _direction(a, b)
    u, v, w = _direction(a, c)
    x, y, z = j * w - k * v, k * u - i * w, i * v - j * u
    d = -(x * a[0] + y * a[1] + z * a[2])
    x, y, z = x * a[3], y * a[3], z * a[3]
    scale = math.gcd(x, y, z, d)
    return (x // scale, y // scale, z // scale, d // scale) if scale else None


def _turned(n: Plane) -> Plane:
    return -n[0], -n[1], -n[2], -n[3]


def _side(n: Plane, a: Point) -> int:
    return n[0] * a[0] + n[1] * a[1] + n[2] * a[2] + n[3] * a[3]


def _crossing(a: Point, b: Point, sa: int, sb: int) -> Point:
    # The normalized point is identical on every incident polygon, whichever way the edge runs.
    x, y, z, w = (sa * q - sb * p for p, q in zip(a, b))
    g = math.gcd(x, y, z, w) * (1 if w > 0 else -1)
    return x // g, y // g, z // g, w // g


def _flat(corners: np.ndarray, tol: float) -> Iterator[tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """The groups of triangles that lie in one plane, up to rounding, with a point of it and a unit normal. The least
    slender triangle of a group comes first.

    Its own plane does not always do. On the rim of a box it is as high as the wall is thick, so that rounding tilts its
    plane, which then misses the other side of the box by far more than tol. The plane is fitted to all of them there."""
    import numpy as np

    a, b, c = corners[:, 0], corners[:, 1], corners[:, 2]
    normal = np.cross(b - a, c - a)
    twice = np.linalg.norm(normal, axis=1)
    height = twice / np.maximum(np.linalg.norm([b - a, c - b, a - c], axis=2).max(axis=0), tol)
    unit = normal / np.where(twice > 0, twice, 1.0)[:, None]
    todo = np.argsort(-height, kind="stable")

    def within(at: np.ndarray, way: np.ndarray, tilt: float) -> np.ndarray:
        """Which of the triangles that are left lie in this plane, or would if it were tilted by up to so much."""
        off = a[todo] - at  # one corner rules out nearly all
        found = np.abs(off @ way) <= tol + tilt * np.linalg.norm(off, axis=1)
        off = corners[todo[found]] - at
        found[found] = (np.abs(off @ way) <= tol + tilt * np.linalg.norm(off, axis=2)).all(axis=1)
        return found

    while len(todo) and height[todo[0]] > tol:
        at, way = a[todo[0]], unit[todo[0]]
        inside = within(at, way, 4 * tol / height[todo[0]])
        if (np.abs((corners[todo[inside]] - at) @ way) > tol).any():
            points = np.unique(corners[todo[inside]].reshape(-1, 3), axis=0)
            middle = points.mean(axis=0)
            fitted = np.linalg.svd(points - middle, full_matrices=False)[2][2]
            inside = within(middle, fitted, 0.0)
            if inside[0]:
                at, way = middle, fitted
            else:  # some of them lie in another plane next to it
                inside = within(at, way, 0.0)
        inside[0] = True
        yield todo[inside], at, way
        todo = todo[~inside]


def _clean(model: MeshModel, tol: float) -> MeshModel:
    """An operand without triangles flatter than tol. Rounding has turned them any way, so they tell nothing about what is
    in front of them and what is behind."""
    from cad_for_ai.kernel.weld import KERNEL

    try:
        return model.evolve(manifold=model.manifold.with_precision(KERNEL)).simplify(tol)
    except CadError:  # it is that thin itself
        return model


def _steep(planes: Sequence[Plane]) -> float:
    """How far three planes are from having a direction in common: 1 for the corner of a box, 0 when they do."""
    sizes = [math.isqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]) for n in planes]
    (a, b, c), (d, e, f), (g, h, i) = ([x / size for x in n[:3]] for n, size in zip(planes, sizes))
    return abs(a * (e * i - f * h) + b * (f * g - d * i) + c * (d * h - e * g))


def _meet(planes: Sequence[Plane]) -> Point | None:
    """Where three planes cross. None when they have a direction in common."""
    (a, b, c, d), (e, f, g, h), (i, j, k, m) = planes
    u, v, w = f * k - g * j, g * i - e * k, e * j - f * i  # second x third
    x, y, z = j * c - k * b, k * a - i * c, i * b - j * a  # third x first
    p, q, r = b * g - c * f, c * e - a * g, a * f - b * e  # first x second
    whole = a * u + b * v + c * w
    if not whole:
        return None
    point = d * u + h * x + m * p, d * v + h * y + m * q, d * w + h * z + m * r, -whole
    scale = math.gcd(*point) * (1 if whole < 0 else -1)
    return point[0] // scale, point[1] // scale, point[2] // scale, point[3] // scale


def _onto(p: Point, planes: list[Plane], reach: float) -> Point:
    """The point next to p that lies in the planes, or in as many as meet within reach, the first ones first."""
    x, y, z, w = p
    axes = [(w, 0, 0, -x), (0, w, 0, -y), (0, 0, w, -z)]  # the planes through p along two axes
    chosen: list[Plane] = []
    best = p
    for plane in planes:
        if len(chosen) == 3:
            break
        three = max(([*chosen, plane, *rest] for rest in combinations(axes, 2 - len(chosen))), key=_steep)
        q = _meet(three)
        if q is not None and math.dist([c / w for c in p[:3]], [c / q[3] for c in q[:3]]) <= reach:
            chosen.append(plane)
            best = q
    return best


def _inside_out(name: str, place: Sequence[float], *, flat: bool = False) -> CadError:
    text = f"{name} is not a valid solid: the body at {[round(float(c), 6) for c in place]} is inside out"
    return CadError("E_MODEL_INVALID", text + " and has no thickness" * flat, _DROP if flat else _REPAIR, param=name)


def _groups(name: str, model: MeshModel, gap: float) -> list[list[MeshModel]]:
    """The bodies of an operand, in groups of bodies that keep clear of each other. What is in front of a face is outside
    of all bodies of its group. Where two bodies touch, it can be inside of the other one.

    Each body has its own voids. The kernel's decompose() looks where one corner of a void lies, and where that touches a
    wall with a second body behind it, it can give the void to that one."""
    import numpy as np

    from cad_for_ai.kernel.bodies import each, judge

    found = judge(model.manifold)
    for fault in found.faults:
        if fault.kind == "inside_out":
            raise _inside_out(name, fault.at_mm)
    bodies = [model._derived(body) for body in each(model.manifold, found)]
    bodies.sort(key=lambda body: body.volume_mm3() < 0)
    low, high = np.array([body.bbox() for body in bodies]).reshape(-1, 2, 3).swapaxes(0, 1)
    groups: list[list[int]] = []
    for k, body in enumerate(bodies):
        volume = body.volume_mm3()  # below zero: a void so thin that judge() leaves it alone
        # the boxes of slanted bodies overlap also where the bodies are far apart
        near = ((low <= high[k] + gap) & (high >= low[k] - gap)).all(axis=1).tolist()
        for group in groups:
            others = [bodies[i] for i in group if near[i]]
            if volume < 0:
                joins = any(2 * (body.manifold ^ other.manifold).volume() < volume for other in others)  # lies in it
            else:
                joins = all(body.min_gap(other, gap) >= gap for other in others)
            if joins:
                group.append(k)
                break
        else:
            if volume < 0:
                raise _inside_out(name, (low[k] + high[k]) / 2, flat=judge(body.manifold).empty)
            groups.append([k])
    return [[bodies[k] for k in group] for group in groups]


def _corners(bodies: Sequence[MeshModel], tol: float) -> tuple[list[list[Point]], float]:
    """The corners of the bodies as exact points, each where the planes of its faces meet, and the longest way that one of
    them was moved for it.

    Rounding has moved the corners of a turned part, so that the triangles of a flat face, and two faces that should lie
    flush, miss a common plane by the last digit. Cuts would leave strips and films of that width. A corner in the plane
    of a face it does not belong to is put into it as well: it may touch the face, and must not stick out behind it. A
    corner that lies in all these planes already stays where it is.
    """
    import numpy as np

    arrays = [body.arrays() for body in bodies]
    starts = np.cumsum([0, *(len(verts) for verts, _, _ in arrays)]).tolist()
    places = np.concatenate([verts for verts, _, _ in arrays])
    tris = np.concatenate([tris.astype(np.int64) + start for (_, tris, _), start in zip(arrays, starts)])
    owner = np.repeat(np.arange(len(bodies)), [len(tris) for _, tris, _ in arrays])
    points = [_point(*row) for row in places.tolist()]
    flush: list[tuple[Plane, list[int]]] = []
    touching: list[tuple[Plane, list[int]]] = []
    others: list[tuple[Plane, list[int]]] = []
    for group, at, normal in _flat(places[tris], tol):
        near = np.abs((places - at) @ normal) <= tol
        near[tris[group]] = False
        if len(group) == 1 and not near.any():
            continue  # the plane of a single triangle goes with its corners
        ids = np.unique(tris[group]).tolist()
        plane = _plane(*(points[i] for i in tris[group[0]].tolist()))
        if plane is None or (max(map(abs, plane)) >> 64 and any(_side(plane, points[i]) for i in ids)):
            # The corners move in any case. A plane with short numbers keeps them and all that follows short.
            a, b, c = (round(x * 2**50) << 20 for x in normal.tolist())
            plane = a, b, c, -round(float(at @ normal) * 2**70)
        (flush if len(np.unique(owner[group])) > 1 else others).append((plane, ids))
        touching.append((plane, near.nonzero()[0].tolist()))
    through: dict[int, list[Plane]] = defaultdict(list)
    for plane, ids in flush + touching + others:
        for i in ids:
            through[i].append(plane)
    moved = 0.0
    for i, planes in through.items():
        if any(_side(plane, points[i]) for plane in planes):
            x, y, z, w = points[i] = _onto(points[i], planes, 64 * tol)
            moved = max(moved, math.dist(places[i], (x / w, y / w, z / w)))
    return [points[start:end] for start, end in pairwise(starts)], moved


def _polygons(model: MeshModel, points: list[Point], became: dict[int, int]) -> list[Polygon]:
    _, triangles, labels = model.arrays()
    polys = []
    for tri, label in zip(triangles.tolist(), labels.tolist()):
        a, b, c = (points[i] for i in tri)
        plane = _plane(a, b, c)
        if plane is not None:  # without area it bounds nothing, and the edges beside it close by themselves
            polys.append(Polygon([a, b, c], plane, became[label]))
    return polys


def _faces(
    operands: Sequence[list[list[MeshModel]]], corners: Iterator[list[Point]], became: Sequence[dict[int, int]]
) -> list[list[list[Polygon]]]:
    """The faces of a and of b, by groups of bodies. corners: those of one body after the other."""
    found = [
        [[p for body in group for p in _polygons(body, next(corners), new)] for group in groups]
        for groups, new in zip(operands, became)
    ]
    return [[faces for faces in groups if faces] for groups in found]


def _split(
    poly: Polygon, plane: Plane, sides: dict[Point, int], front: list[Polygon], back: list[Polygon], coplanar: int = 0
) -> None:
    """Clip one convex polygon. Coplanar 0 drops partition faces, +/-1 routes a boundary."""
    vertices = poly.vertices
    values = []
    for p in vertices:
        if p not in sides:
            sides[p] = _side(plane, p)
        values.append(sides[p])
    positive, negative = max(values) > 0, min(values) < 0
    if not positive and not negative:
        if coplanar:
            (front if coplanar > 0 else back).append(poly)
        return
    if not negative or not positive:
        (front if positive else back).append(poly)
        return
    left: list[Point] = []
    right: list[Point] = []
    for i, (p, value) in enumerate(zip(vertices, values)):
        prev = values[i - 1]
        if value > 0 > prev or value < 0 < prev:
            crossing = _crossing(vertices[i - 1], p, prev, value)
            left.append(crossing)
            right.append(crossing)
        if value >= 0:
            left.append(p)
        if value <= 0:
            right.append(p)
    front.append(Polygon(left, poly.plane, poly.label))
    back.append(Polygon(right, poly.plane, poly.label))


def _extent(poly: Polygon) -> tuple[float, float]:
    """The area of a polygon and the length of its border."""
    points = [(x / w, y / w, z / w) for x, y, z, w in poly.vertices]
    (x, y, z), *rest = points
    area = 0.0
    for (i, j, k), (p, q, r) in pairwise((a - x, b - y, c - z) for a, b, c in rest):
        area += math.hypot(j * r - k * q, k * p - i * r, i * q - j * p) / 2
    return area, sum(math.dist(p, q) for p, q in pairwise([*points, points[0]]))


def _tell(walls: list[Polygon], crumb: float) -> bool:
    """Whether the faces in one plane tell what is in front of it and what is behind. They do not where a solid touches
    itself: some look the other way there, or all there is may be the crumb of a tip that rounding has pushed through."""
    if any(p.plane != walls[0].plane for p in walls):
        return False
    return any(area > crumb * border for area, border in map(_extent, walls))


def _deep(piece: Polygon, side: int, boundary: list[Polygon], corners: np.ndarray, slack: float) -> bool:
    """Whether it is inside of the solid right in front of a piece (side 1) or behind it (-1): a ray from there leaves the
    solid more often than it enters it. Unlike the look of a single face, this holds where a surface crosses itself.
    The rounded corners (x, y, z of the three corners of every face) only tell which faces the ray may go through."""
    a, b, c = next(three for three in combinations(piece.vertices, 3) if _plane(*three))
    off = *piece.plane[:3], 0
    k = 0
    while True:  # a ray through an edge does not count, the next one starts elsewhere and goes another way
        k += 1
        x, y, z, w = start = _crossing(a, _crossing(b, c, k, -1), k, -2)
        far = k + 3, k * k + 7, 2 * k - 5, 0  # the point at infinity that it goes to
        # as seen along the ray, which is at (0, 0) then: it goes through where all three edges turn the same way round it
        right, up = (corners[i] - at / w - (corners[2] - z / w) * (far[i] / far[2]) for i, at in enumerate((x, y)))
        turn = right * up[[1, 2, 0]] - up * right[[1, 2, 0]]
        near = (turn >= -slack).all(axis=0) | (turn <= slack).all(axis=0)
        depth = 0
        for i in near.nonzero()[0].tolist():
            face = boundary[i]
            here, there = _side(face.plane, start) or side * _side(face.plane, off), _side(face.plane, far)
            if here < 0 < there or there < 0 < here:
                edges = pairwise([*face.vertices, face.vertices[0]])
                turns = [_side(_plane(p, q, far) or (0, 0, 0, 0), start) for p, q in edges]
                if min(turns) < 0 < max(turns):
                    continue
                if 0 in turns:
                    break
                depth += 1 if there > 0 else -1
        else:
            return depth > 0


def _clip(ctx: Ctx, source: list[Polygon], boundary: list[Polygon], *, inside: bool, side: int) -> list[Polygon]:
    """The pieces of the source polygons that lie inside, or outside, the solid with this boundary.

    Only regions reached by a source polygon are divided, by the outward planes of the boundary. Empty front regions are
    outside and empty back regions inside; where the faces in the plane do not tell, a ray does. A piece in such a plane
    borders on two regions. The one in front of the piece itself (side 1) or behind it (-1) counts, whichever way the face
    looks that gave the plane.
    """
    import numpy as np

    corners = np.array([[(x / w, y / w, z / w) for x, y, z, w in poly.vertices] for poly in boundary]).T.copy()
    size = float(np.abs(corners).max())
    result: list[Polygon] = []
    stack = [(source, boundary)]
    work = 0
    while stack:
        ctx.check_cancel()
        polygons, cutters = stack.pop()
        work += len(polygons) + len(cutters)
        if work > _MAX_WORK or len(result) + len(polygons) + len(cutters) > _MAX_FRAGMENTS:
            raise CadError("E_TOO_LARGE", "exact boolean exceeded the polygon partition budget", _REDUCE)
        plane = cutters[len(cutters) // 2].plane
        behind = _turned(plane)
        sides: dict[Point, int] = {}
        front: list[Polygon] = []
        back: list[Polygon] = []
        for poly in polygons:
            _split(poly, plane, sides, front, back, side if poly.plane == plane else -side)
        walls: list[Polygon] = []
        front_cutters: list[Polygon] = []
        back_cutters: list[Polygon] = []
        for poly in cutters:
            if poly.plane == plane or poly.plane == behind:
                walls.append(poly)
            else:
                _split(poly, plane, sides, front_cutters, back_cutters)
        for group, rest, region_inside in ((front, front_cutters, False), (back, back_cutters, True)):
            if group:
                if rest:
                    stack.append((group, rest))
                    continue
                if not _tell(walls, _CRUMB * size):
                    region_inside = _deep(group[0], side, boundary, corners, _FLUSH * size * size)
                if inside == region_inside:
                    result.extend(group)
    return result


def _bounding(
    ctx: Ctx, faces: list[Polygon], others: list[list[Polygon]], inside: bool, sides: tuple[int, ...]
) -> list[Polygon]:
    """The pieces of faces that are inside of every other solid, or outside of every one, judged on these sides (a row
    of _KEPT)."""
    for other in others:
        faces = _clip(ctx, faces, other, inside=inside, side=sides[0])
        for side in sides[1:]:
            planes = {way for p in other for way in (p.plane, _turned(p.plane))}
            flush = [p for p in faces if p.plane in planes]  # the others have the same on both sides
            if flush:
                faces = [p for p in faces if p.plane not in planes] + _clip(ctx, flush, other, inside=inside, side=side)
    return faces


def _united(ctx: Ctx, groups: list[list[Polygon]]) -> list[Polygon]:
    """The faces round all groups together. Each one is to those after it what a is to b."""
    of_a, of_b = _KEPT["union"]
    found: list[Polygon] = []
    for k, faces in enumerate(groups):
        found += _bounding(ctx, _bounding(ctx, faces, groups[:k], *of_b), groups[k + 1 :], *of_a)
    return found


def _solids(ctx: Ctx, a: list[list[Polygon]], b: list[list[Polygon]], op: str) -> list[list[Polygon]]:
    """The pieces that bound the result, solid by solid. A union joins all that touches. In a cut and an intersection each
    body of a stays a body of its own, also where it touches the next one, and so does each body of b in the latter."""
    of_a, of_b = _KEPT[op]
    if op == "union":
        found = [_united(ctx, a + b)]
    elif op == "cut":
        tool, found = _united(ctx, b), []
        for body in a:
            walls = _bounding(ctx, tool, [body], *of_b)
            found.append(_bounding(ctx, body, b, *of_a))
            found[-1] += [Polygon(p.vertices[::-1], _turned(p.plane), p.label) for p in walls]
    else:
        found = [
            _bounding(ctx, body, [other], *of_a) + _bounding(ctx, other, [body], *of_b) for body in a for other in b
        ]
    return [pieces for pieces in found if pieces]


def _floating_volume(models: Sequence[MeshModel], operands: Sequence[list[list[MeshModel]]], op: str) -> float:
    """The volume that the floating-point kernel finds, set as fine as it goes."""
    from manifold3d import Manifold, OpType

    from cad_for_ai.kernel.weld import KERNEL

    def united(model: MeshModel, groups: list[list[MeshModel]]) -> Manifold:
        """The kernel counts twice what bodies of an operand have in common, so that they are united first. An operand
        without such bodies stays as it is: then the volume tells also when the groups are wrong."""
        if len(groups) > 1:
            bodies = [body.manifold.with_precision(KERNEL) for group in groups for body in group]
            whole = Manifold.batch_boolean(bodies, OpType.Add)
            if whole.volume() < model.volume_mm3():
                return whole
        return model.manifold.with_precision(KERNEL)

    if op == "union":
        a, b = map(united, models, operands)
        return (a + b).volume()
    a, b = (model.manifold.with_precision(KERNEL) for model in models)
    return (a - united(models[1], operands[1]) if op == "cut" else a ^ b).volume()


def _line(a: Point, b: Point) -> Line:
    """Canonical projective line, shared by every partial overlap on this edge."""
    i, j, k = _direction(a, b)
    u, v, w = a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]
    g = math.gcd(i, j, k, u, v, w) * (1 if (i or j or k) > 0 else -1)
    return i // g, j // g, k // g, u // g, v // g, w // g


def _volume(pieces: list[Polygon]) -> float:
    """The volume that they enclose, summed in units of 2 ** -_BITS."""
    total = 0
    for poly in pieces:
        (x, y, z, u), *rest = poly.vertices
        for (i, j, k, v), (p, q, r, w) in pairwise(rest):
            volume = x * (j * r - k * q) + y * (k * p - i * r) + z * (i * q - j * p)
            total += (volume << _BITS) // (u * v * w)
    return total / (6 << _BITS)


def _borders(ctx: Ctx, pieces: list[Polygon]) -> tuple[dict[Face, list[Edge]], Edge | None]:
    """The directed edges round each face, and one where more than two faces meet, so that the solid only touches itself.

    The cuts between pieces of one face are gone, and an edge ends where another face begins or ends. Along a line, every
    directed edge counts +1 from its start on and -1 from its end on. Where the sum of a face is zero, it has pieces on
    both sides or on none."""
    lines: dict[Line, dict[Face, Counter[Point]]] = defaultdict(lambda: defaultdict(Counter))
    for index, poly in enumerate(pieces):
        if index % 256 == 0:
            ctx.check_cancel()
        face = poly.plane, poly.label
        for i, b in enumerate(poly.vertices):
            a = poly.vertices[i - 1]
            change = lines[_line(a, b)][face]
            change[a] += 1
            change[b] -= 1
    borders: dict[Face, list[Edge]] = defaultdict(list)
    touch = None
    for line, faces in lines.items():
        stops = {p for change in faces.values() for p, n in change.items() if n}
        axis = next(i for i in range(3) if line[i])
        order = sorted(stops, key=lambda p: Fraction(p[axis], p[3]))
        net = dict.fromkeys(faces, 0)
        for p, q in pairwise(order):
            for face, change in faces.items():
                net[face] += change[p]
                borders[face] += [(p, q)] * net[face] if net[face] > 0 else [(q, p)] * -net[face]
            if sum(map(abs, net.values())) > 2:
                touch = p, q
    return borders, touch


def _rings(edges: list[tuple[int, int]], at: np.ndarray) -> list[list[int]]:
    """The closed outlines that directed edges with the face on their left make. Where several leave a corner, the next
    one clockwise from the way back belongs to the same piece of the face, so that outlines touch but never cross."""
    onward: dict[int, list[int]] = defaultdict(list)
    for i, k in edges:
        onward[i].append(k)

    def turn(before: int, here: int, after: int) -> float:
        (a, b), (c, d) = at[before] - at[here], at[after] - at[here]
        return math.atan2(b * c - a * d, a * c + b * d) % math.tau or math.tau

    rings = []
    for start in sorted(onward, key=lambda i: len(onward[i])):
        while onward[start]:
            ring = [start, onward[start].pop()]
            while ring[-1] != start:
                ways = onward[ring[-1]]
                if len(ways) > 1:
                    ways.sort(key=lambda k: turn(ring[-2], ring[-1], k), reverse=True)
                ring.append(ways.pop())
            rings.append(ring[:-1])
    return rings


def _assemble(ctx: Ctx, solids: list[dict[Face, list[Edge]]], table: NameTable) -> MeshModel:
    """The mesh of the faces within these borders. Solids have no corner in common, so that they stay apart where they touch.

    Where an operand crosses itself by rounding instead of touching itself, a cut along that place leaves an opening
    between the faces. The mesh builder closes openings no wider than a corner and refuses a surface that stays open."""
    import numpy as np
    from manifold3d import triangulate

    from cad_for_ai.kernel.mesh import MeshModel

    verts, triangles, labels = [], [], []
    start = 0
    for borders in solids:
        index: dict[Point, int] = {}
        outlines = {
            face: [(index.setdefault(p, len(index)), index.setdefault(q, len(index))) for p, q in edges]
            for face, edges in borders.items()
        }
        at = np.array([(x / w, y / w, z / w) for x, y, z, w in index])  # the only rounding
        for (plane, label), edges in outlines.items():
            ctx.check_cancel()
            axis = max(range(3), key=lambda i: abs(plane[i]))
            flat = at[:, [(axis + 1) % 3, (axis + 2) % 3][:: 1 if plane[axis] > 0 else -1]]
            rings = _rings(edges, flat)
            made = triangulate([flat[ring] for ring in rings], allow_convex=False)
            triangles.append(np.concatenate(rings)[made] + start)
            labels += [label] * len(made)
        verts.append(at)
        start += len(at)
    corners = np.concatenate(verts)
    reach = _SMALL * math.dist(corners.min(axis=0), corners.max(axis=0))
    arrays = corners, np.concatenate(triangles), np.array(labels)
    return MeshModel.from_arrays(*arrays, table, feature=ctx.feature, weld_mm=reach)


def _at(*points: Point) -> list[float]:
    """The middle of the points, for a message."""
    return [round(sum(p[i] / p[3] for p in points) / len(points), 6) for i in range(3)]


def _flaw(ctx: Ctx, mesh: MeshModel) -> tuple[str, list[float]] | None:
    """What check.solid has against a mesh, and where. That it is thin is no flaw: the exact result is that thin there,
    like the rim between two balls."""
    found = ctx.call("check.solid", model=mesh)
    if found.data["valid"]:
        return None
    why = next(str(check.why) for check in found.checks if check.id == "solid.valid").split(", ")
    flaws = [reason for reason in why if not reason.endswith(("slivers", "without thickness"))]
    if not flaws:
        return None
    spots = [[round(float(c), 6) for c in finding.at] for finding in found.findings if finding.code != "SOLID_SLIVER"]
    return ", ".join(flaws), spots[0] if spots else []


def _without_films(mesh: MeshModel, a: MeshModel, b: MeshModel) -> tuple[MeshModel, int, list[float]]:
    """The mesh without the films that are left where faces of the parts would lie flush, were it not for the rounding of
    their corners (7 digits in an STL file), the number of its bodies, and the volumes of the films. When there is no
    body, the films are the result."""
    import numpy as np

    from cad_for_ai.kernel.bodies import CONTACT_MM, without_crumbs
    from cad_for_ai.kernel.weld import rounding

    corners = [model.arrays()[0] for model in (a, b)]
    off = np.max([rounding(verts, np.abs(verts).max(axis=0)) for verts in corners], axis=0)
    # far from the origin that is much: a body as thick as a contact always stays
    left, volumes, films = without_crumbs(mesh.manifold, np.minimum(off, CONTACT_MM / 8))
    return mesh._derived(left) if len(volumes) and len(films) else mesh, int((volumes > 0).sum()), films.tolist()


def _tidy(
    ctx: Ctx, mesh: MeshModel, volume: float, touch: Edge | None, a: MeshModel, b: MeshModel
) -> tuple[MeshModel, int, list[float]]:
    """The mesh without needless corners, without edges and triangles that are too small to have a direction, and without
    films (as _without_films gives it). It has to keep the volume before that, and to pass check.solid after it."""
    size = math.dist(*mesh.bbox())
    error = None
    for tol in (_SMALL * size, _FLUSH * size):  # the second for a skin that is hardly thicker than the first
        try:
            out = mesh.simplify(tol)
        except CadError:  # nothing is left
            continue
        if not math.isclose(out.volume_mm3(), volume, rel_tol=1e-8):
            continue
        out, bodies, films = _without_films(out, a, b)  # some of them come loose only now
        flaw = _flaw(ctx, out)
        if flaw is None:
            return out, bodies, films
        why, place = flaw
        error = CadError("E_GEOM_OP_FAILED", f"the mesh of the result is not valid at {place}: {why}", _MOVE)
        if touch or "non-manifold" in why:
            text = f"the result would touch itself along an edge only, at {_at(*touch) if touch else place}"
            error = CadError("E_GEOM_OP_FAILED", text, "let the parts overlap there or leave a gap")
    # A narrow wedge loses too large a share of its volume that way. It stays as it is.
    if error is None and math.isclose(mesh.volume_mm3(), volume, rel_tol=1e-8):
        out, bodies, films = _without_films(mesh, a, b)
        if _flaw(ctx, out) is None:
            return out, bodies, films
    raise error or CadError("E_GEOM_OP_FAILED", _NO_MESH, _MOVE)


def _film(pieces: list[Polygon]) -> tuple[float, float]:
    """The volume that the pieces enclose, and the mean way through it: twice the volume by the area. Seen from one of the
    corners, since the sum of an open surface, such as a single strip, depends on where the origin is. In rounded numbers
    a long strip, 1e-13 mm wide, would seem to be a tenth of a millimetre thick."""
    x, y, z, w = pieces[0].vertices[0]
    seen = [
        poly._replace(vertices=[(i * w - x * v, j * w - y * v, k * w - z * v, v * w) for i, j, k, v in poly.vertices])
        for poly in pieces
    ]
    volume, area = abs(_volume(seen)), sum(_extent(poly)[0] for poly in seen)
    return volume, 2 * volume / area if area else 0.0


def _broken(ctx: Ctx, a: MeshModel, b: MeshModel) -> CadError | None:
    """The error for an operand that is no valid solid itself."""
    from cad_for_ai.kernel.bodies import judge

    for name, operand in (("a", a), ("b", b)):
        flaw = _flaw(ctx, operand)
        if flaw is not None:
            # mesh.repair puts whole bodies right, but not a surface that crosses or touches itself
            whole = any(fault.kind != "flat" for fault in judge(operand.manifold).faults)
            text = f"{name} is not a valid solid at {flaw[1]}: {flaw[0]}"
            return CadError("E_MODEL_INVALID", text, _REPAIR if whole else _CROSSED, param=name)
    return None


def _explain(ctx: Ctx, error: CadError, a: MeshModel, b: MeshModel, pieces: list[Polygon], volume: float) -> CadError:
    """The error that helps on: next to nothing is left, or an operand is broken itself. If neither, it states the volume,
    since both kernels have found it."""
    if error.code not in ("E_GEOM_OP_FAILED", "E_MODEL_INVALID", "E_GEOM_EMPTY"):
        return error  # too large, cancelled, out of time
    left, thickness = _film(pieces)
    if thickness < _FILM * min(math.dist(*a.bbox()), math.dist(*b.bbox())):
        return CadError("E_GEOM_EMPTY", f"what is left is a film of {left:.3g} mm3, too thin for a mesh", _NONE)
    if error.code != "E_GEOM_OP_FAILED":  # from the mesh builder, about corners that nobody has seen
        error = CadError("E_GEOM_OP_FAILED", _NO_MESH, _MOVE)
    return _broken(ctx, a, b) or CadError(error.code, f"{error.msg}. The exact volume is {volume:.6g} mm3", error.fix)


def boolean(ctx: Ctx, a: MeshModel, b: MeshModel, op: str) -> tuple[MeshModel, float, float, int]:
    """The result, its exact volume, by how much that may be off because corners of a and b were moved into the planes of
    their faces, and the number of bodies."""
    from cad_for_ai.kernel.mesh import _merge_materials, number_pieces
    from cad_for_ai.kernel.names import NameTable, piece_base
    from cad_for_ai.kernel.trace import note, rows

    if a.tris() + b.tris() > _MAX_TRIANGLES:
        raise CadError("E_TOO_LARGE", f"exact booleans accept up to {_MAX_TRIANGLES} input triangles in total", _REDUCE)
    # Equal names of the two operands are different faces: every face gets a label of its own.
    table, new = NameTable(), count(1)
    materials = list(a.materials)
    became: list[dict[int, int]] = []
    for model, names in ((a, a.names), (b, _merge_materials(materials, a.names, b.materials, b.names))):
        became.append({label: next(new) for label in sorted(model.label_groups())})
        for old, label in became[-1].items():
            table.add(names.name(old) or "mesh.surface", [label], material=names.material(old))
    tol = _FLUSH * max(abs(c) for model in (a, b) for corner in model.bbox() for c in corner)
    clean = [_clean(model, tol) for model in (a, b)]
    operands = [_groups(name, model, 64 * tol) for name, model in zip("ab", clean)]
    corners, moved = _corners([body for groups in operands for group in groups for body in group], tol)
    if a.tris() + b.tris() > sum(model.tris() for model in clean):
        moved += tol  # at most: a corner that went lay that near to the surface
    solids = _solids(ctx, *_faces(operands, iter(corners), became), op)
    pieces = [p for found in solids for p in found]
    volume, area = _volume(pieces), a.area_mm2() + b.area_mm2()
    # The partition takes both operands for solids. Where one crosses itself, only the volume gives it away.
    off = abs(volume - _floating_volume((a, b), operands, op))
    if off > 8 * tol * area:
        text = f"the exact volume, {volume:.6g} mm3, and that of the floating-point kernel differ by {off:.3g} mm3"
        raise _broken(ctx, a, b) or CadError(
            "E_GEOM_OP_FAILED", text, "move a part a little and repeat, or use mesh.boolean"
        )
    if not solids:
        raise CadError("E_GEOM_EMPTY", "the boolean has no remaining volume", _NONE)
    try:
        borders = [_borders(ctx, found) for found in solids]
        touch = next((edge for _, edge in borders if edge is not None), None)
        mesh = _assemble(ctx, [faces for faces, _ in borders], table)
        output, bodies, films = _tidy(ctx, mesh, volume, touch, a, b)
    except CadError as error:
        raise _explain(ctx, error, a, b, pieces, volume) from error
    if films:
        share = sum(map(abs, films))
        text = f"{len(films)} film{'s' * (len(films) > 1)} too thin for a body ({share:.3g} mm3 in total"
        if bodies:
            code, text = "W_SLIVERS_REMOVED", f"removed {text}, which volume_mm3 still counts)"
        else:
            code, text = "W_BODIES_FAULTY", f"the result is no more than {text})"
        ctx.warn(code, text, count=len(films), volume_mm3=share)
    left_over = {i for i, _ in output.names.items()}
    ours, theirs = ({piece_base(str(table.name(i))) for i in faces.values()} for faces in became)
    names = number_pieces(table, ours & theirs, output.manifold.to_mesh64(), [faces.values() for faces in became])
    out = output.evolve(names=names.subset(left_over), materials=tuple(materials))
    left_of = [rows((old, new) for old, new in faces.items() if old and new in left_over) for faces in became]
    note(out, *zip((a, b), left_of))
    if op == "union" and (gone := set(table.materials().values()) - set(out.names.materials().values())):
        lost = [materials[i].name for i in sorted(gone)]
        text = f"no face with the material {', '.join(lost)} is left, other bodies cover them all"
        ctx.warn("W_ATTRIBUTES_LOST", text, lost=lost)
    return out, volume, moved * area, bodies
