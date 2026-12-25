"""Exact polyhedral CSG for modest meshes.

Points use homogeneous integers (X,Y,Z,W), with W positive. Every finite binary64
input is represented exactly. Signed plane tests, clipping, and oriented volume
use integers until the final division. The persisted triangle mesh uses doubles.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from fractions import Fraction
from typing import TYPE_CHECKING, NamedTuple

from cad_for_ai.core.errors import CadError

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable

Point = tuple[int, int, int, int]
Plane = tuple[int, int, int, int]
Line = tuple[int, int, int, int, int, int]
_MAX_TRIANGLES = 8192
_MAX_WORK = 6_000_000
_MAX_FRAGMENTS = 120_000
_REDUCE = "use mesh.decimate on a copy or use mesh.boolean for a floating-point result"
_FIX = "check the meshes with check.solid and avoid zero-thickness contacts"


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


def _plane(a: Point, b: Point, c: Point) -> Plane:
    i, j, k = _direction(a, b)
    u, v, w = _direction(a, c)
    x, y, z = j * w - k * v, k * u - i * w, i * v - j * u
    d = -(x * a[0] + y * a[1] + z * a[2])
    x, y, z = x * a[3], y * a[3], z * a[3]
    scale = math.gcd(x, y, z, d)
    if not scale:
        raise CadError("E_MODEL_INVALID", "input contains a zero-area triangle", _FIX)
    return x // scale, y // scale, z // scale, d // scale


def _side(n: Plane, a: Point) -> int:
    return n[0] * a[0] + n[1] * a[1] + n[2] * a[2] + n[3] * a[3]


def _crossing(a: Point, b: Point, sa: int, sb: int) -> Point:
    # The normalized point is identical on every incident polygon, whichever way the edge runs.
    x, y, z, w = (sa * q - sb * p for p, q in zip(a, b))
    g = math.gcd(x, y, z, w) * (1 if w > 0 else -1)
    return x // g, y // g, z // g, w // g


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


def _clip(ctx: Ctx, source: list[Polygon], boundary: list[Polygon], *, inside: bool, keep_facing: int) -> list[Polygon]:
    """Partition only regions reached by a source polygon, using the other solid's outward planes.

    Empty front regions are outside and empty back regions inside. At coincident
    support planes, keep_facing assigns same (+1) or opposite (-1) oriented surfaces
    to one operand. Zero discards duplicates in the second operand.
    """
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
        sides: dict[Point, int] = {}
        front: list[Polygon] = []
        back: list[Polygon] = []
        for poly in polygons:
            take = keep_facing and ((poly.plane == plane) == (keep_facing == 1))
            _split(poly, plane, sides, front, back, 1 if bool(take) != inside else -1)
        front_cutters: list[Polygon] = []
        back_cutters: list[Polygon] = []
        for poly in cutters:
            if poly.plane != plane:
                _split(poly, plane, sides, front_cutters, back_cutters)
        for group, rest, region_inside in ((front, front_cutters, False), (back, back_cutters, True)):
            if group:
                if rest:
                    stack.append((group, rest))
                elif inside == region_inside:
                    result.extend(group)
    return result


def _line(a: Point, b: Point) -> Line:
    """Canonical projective line, shared by every partial overlap on this edge."""
    i, j, k = _direction(a, b)
    u, v, w = a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]
    g = math.gcd(i, j, k, u, v, w) * (1 if (i or j or k) > 0 else -1)
    return i // g, j // g, k // g, u // g, v // g, w // g


def _fan_point(a: Point, b: Point, c: Point) -> Point:
    """An interior point of a convex polygon using positive weights on three non-collinear vertices."""
    # Equal Euclidean weights avoid placing the fan centre arbitrarily close
    # to the vertex with the largest denominator.
    x, y, z, w = (i * b[3] * c[3] + j * a[3] * c[3] + k * a[3] * b[3] for i, j, k in zip(a, b, c))
    g = math.gcd(x, y, z, w)
    return x // g, y // g, z // g, w // g


def _tetrahedron(a: Point, b: Point, c: Point) -> Fraction:
    x, y, z, u = a
    i, j, k, v = b
    p, q, r, w = c
    return Fraction(x * (j * r - k * q) + y * (k * p - i * r) + z * (i * q - j * p), 6 * u * v * w)


def _assemble(ctx: Ctx, polygons: list[Polygon], table: NameTable) -> tuple[MeshModel, float]:
    """Conform T-junctions before triangulation. Reject non-manifold boundaries before rounding."""
    import numpy as np

    from cad_for_ai.kernel.mesh import MeshModel

    if not polygons:
        raise CadError("E_GEOM_EMPTY", "the boolean has no remaining volume", "check the overlap and operation")
    lines: dict[Line, set[Point]] = defaultdict(set)
    for poly in polygons:
        for i, b in enumerate(poly.vertices):
            a = poly.vertices[i - 1]
            lines[_line(a, b)].update((a, b))
    ordered: dict[Line, tuple[list[Point], dict[Point, int]]] = {}
    for line, points in lines.items():
        axis = next(i for i in range(3) if line[i])
        seq = sorted(points, key=lambda p: Fraction(p[axis], p[3]))
        ordered[line] = seq, {point: j for j, point in enumerate(seq)}
    indices: dict[Point, int] = {}
    edges: Counter[tuple[int, int]] = Counter()
    triangles = []
    labels = []
    volume = Fraction()
    for index, (points, _, label) in enumerate(polygons):
        if index % 256 == 0:
            ctx.check_cancel()
        loop = []
        for i, b in enumerate(points):
            a = points[i - 1]
            seq, locations = ordered[_line(a, b)]
            lo, hi = locations[a], locations[b]
            loop.extend(seq[lo:hi] if lo < hi else seq[hi + 1 : lo + 1][::-1])
        mid = _fan_point(points[0], points[1], points[2]) if len(loop) > 3 else loop[0]
        origin = indices.setdefault(mid, len(indices))
        for j, q in enumerate(loop):
            p = loop[j - 1]
            i = indices.setdefault(p, len(indices))
            k = indices.setdefault(q, len(indices))
            edges[i, k] += 1
            if mid != p and mid != q:
                volume += _tetrahedron(mid, p, q)
                triangles.append((origin, i, k))
                labels.append(label)
        if len(triangles) > _MAX_FRAGMENTS * 4:
            raise CadError("E_TOO_LARGE", "exact boolean exceeded the triangulation budget", _REDUCE)
    if volume <= 0:
        raise CadError("E_GEOM_EMPTY", "no positive enclosed volume", "check the volume of overlap")
    if any(n != 1 or edges[b, a] != 1 for (a, b), n in edges.items()):
        raise CadError("E_GEOM_OP_FAILED", "result has an open or non-manifold edge", _FIX)
    verts = [(x / w, y / w, z / w) for x, y, z, w in indices]
    unique = dict.fromkeys(verts)
    if len(unique) != len(verts):
        # A cut by nearly coplanar *extensions* of a triangle can produce
        # subdivisions that round to the same point. Drop only triangles
        # collapsed by the final conversion. Manifold and volume must agree.
        index_of = {p: i for i, p in enumerate(unique)}
        ids = [index_of[p] for p in verts]
        verts = list(unique)
        kept, tags = [], []
        for tri, tag in zip(triangles, labels):
            i, j, k = (ids[v] for v in tri)
            if i != j and j != k and k != i:
                kept.append((i, j, k))
                tags.append(tag)
        triangles, labels = kept, tags
    out = MeshModel.from_arrays(
        np.asarray(verts), np.asarray(triangles), np.asarray(labels), table, feature=ctx.feature
    )
    exact = float(volume)
    if not math.isclose(out.volume_mm3(), exact, rel_tol=1e-8):
        raise CadError("E_GEOM_OP_FAILED", "the stored mesh cannot reproduce the exact volume", _FIX)
    return out, exact


def _polygons(model: MeshModel, became: dict[int, int]) -> list[Polygon]:
    vertices, triangles, labels = model.arrays()
    pts = [_point(float(x), float(y), float(z)) for x, y, z in vertices]
    polys = []
    for tri, label in zip(triangles, labels):
        a, b, c = (pts[i] for i in tri)
        polys.append(Polygon([a, b, c], _plane(a, b, c), became[int(label)]))
    return polys


def boolean(ctx: Ctx, a: MeshModel, b: MeshModel, op: str) -> tuple[MeshModel, float]:
    from cad_for_ai.kernel.mesh import number_pieces
    from cad_for_ai.kernel.names import NameTable, piece_base
    from cad_for_ai.kernel.trace import note, rows

    if a.tris() + b.tris() > _MAX_TRIANGLES:
        raise CadError("E_TOO_LARGE", f"exact booleans accept up to {_MAX_TRIANGLES} input triangles in total", _REDUCE)
    # Equal names of the two operands are different faces: every operand and name gets a label of its own.
    table = NameTable()
    became: list[dict[int, int]] = []
    for model in (a, b):
        faces: dict[str, int] = {}
        became.append({})
        for label in sorted(model.label_groups()):
            name = model.names.name(label) or "mesh.surface"
            if name not in faces:
                faces[name] = table.next_label()
                table.add(name, [faces[name]])
            became[-1][label] = faces[name]
    left, right = map(_polygons, (a, b), became)
    first = _clip(ctx, left, right, inside=op == "intersect", keep_facing=-1 if op == "cut" else 1)
    second = _clip(ctx, right, left, inside=op != "union", keep_facing=0)
    if op == "cut":
        second = [Polygon(p.vertices[::-1], p.plane, p.label) for p in second]
    output, volume = _assemble(ctx, first + second, table)
    left_over = {i for i, _ in output.names.items()}
    ours, theirs = ({piece_base(str(table.name(i))) for i in faces.values()} for faces in became)
    names = number_pieces(table, ours & theirs, output.manifold.to_mesh64(), [faces.values() for faces in became])
    out = output.evolve(names=names.subset(left_over))
    left_of = [rows((old, new) for old, new in faces.items() if old and new in left_over) for faces in became]
    note(out, *zip((a, b), left_of))
    return out, volume
