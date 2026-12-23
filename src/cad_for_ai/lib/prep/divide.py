"""Split oversized models on indexed parallel planes, optionally drilling matched glue dowels.

A joint is what glues one solid body of a piece to one solid body of the piece across the cut. A piece can hold several
loose bodies (the two legs of a U), and each of them needs dowels of its own. A dowel can stand wherever both pieces are
solid round its hole, wall included, over the whole depth: the room of a joint. Behind a slanted cut or beside a bore it
is much smaller than the contact. Two dowels keep a joint from turning about one: a plain face gets them at a quarter and
three quarters of its length, any other room (a ring, a frame, an L, several faces, the middle of a slanted bar) as deep
inside it as leaves at least SPREAD of the largest distance two dowels could have.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Sequence
from functools import cached_property, partial
from typing import TYPE_CHECKING, Any

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.prep.place import FIT_TOL_MM, bed_size, place_points

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx

_LIMIT = 128
_AXES = "xyz"
CONTACT_MM2 = 1e-6  # smaller common areas are rounding noise between pieces that meet in an edge or a corner
SPREAD = 0.7
FILM_MM = 1e-4  # a gap or a film this thin at a cut is its rounding error
_UPRIGHT = (  # turns an axis upwards, with the other two in the order _caps leaves them in
    ((0, 1, 0, 0), (0, 0, 1, 0), (1, 0, 0, 0)),
    ((1, 0, 0, 0), (0, 0, 1, 0), (0, 1, 0, 0)),
    ((1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0)),
)


def _turn(model: MeshModel, bed: Sequence[float]) -> float | None:
    pts = model.arrays()[0]
    check = place_points(pts, bed)
    if check.fits:
        return 0.0
    if check.height_fits and check.turn_deg is not None and place_points(pts, bed, check.turn_deg).fits:
        return check.turn_deg
    return None


def _plans(size: np.ndarray, bed: Sequence[float]) -> list[tuple[int, int, int]]:
    """Fewest equal-spaced cutting planes first, then fewer tiles and cuts along the longer axis."""
    width, depth, height = bed_size(bed)
    x, y, z = map(float, size)

    def count(span: float, capacity: float) -> int:
        return max(1, math.ceil((span - FIT_TOL_MM) / capacity))

    nz = count(z, height)
    dx, dy = (count(span, math.hypot(width, depth)) for span in (x, y))
    limit = min(count(x, width) + count(y, depth), count(x, depth) + count(y, width))
    plans = [
        (nx, ny, nz)
        for nx in range(dx, min(limit, _LIMIT) + 1)
        for ny in range(dy, min(limit - nx, _LIMIT) + 1)
        if nx * ny * nz <= _LIMIT
    ]
    return sorted(plans, key=lambda p: (sum(p), math.prod(p), -(p[0] if x >= y else p[1]), p))


def _face_at(points: np.ndarray, triangles: np.ndarray, axis: int, at: float) -> float | None:
    """Where to cut when a face of the model lies at the cut but for rounding (single precision in an STL file), else an
    edge, such as the end of a round hole: on its outer side. Otherwise a film of the solid behind it stays on the other
    piece and holds its loose bodies together."""
    near = np.abs(points[:, axis] - at) < FILM_MM
    if near.any():
        corners = near[triangles]
        count = corners.sum(axis=1)
        for least in (3, 2):
            there = count >= least
            a, b, c = np.moveaxis(points[triangles[there]], 1, 0)
            if len(a):
                looks_up = np.cross(b - a, c - a)[:, axis].sum() > 0
                levels = points[triangles[there][corners[there]], axis]
                return float(levels.max() if looks_up else levels.min())
    return None


def _without_films(piece: MeshModel, axis: int) -> MeshModel:
    """A piece without the bodies that are only a rounding error thick: what a cut leaves of a separate solid that ends
    there."""
    bodies = piece.body_manifolds()
    boxes = [np.reshape(body.bounding_box(), (2, 3)) for body in bodies]
    solid = [body for body, (lo, hi) in zip(bodies, boxes) if hi[axis] - lo[axis] > FILM_MM]
    if len(solid) in (0, len(bodies)):
        return piece
    return piece.evolve(manifold=manifold3d.Manifold.batch_boolean(solid, manifold3d.OpType.Add))


def _partition(ctx: Ctx, model: MeshModel, steps: tuple[int, ...]) -> tuple[list[MeshModel], list[list[Any]]]:
    lo, hi = np.asarray(model.bbox())
    points, triangles, _ = model.arrays()
    parts = [model]
    cuts = []
    for axis in np.argsort(lo - hi, kind="stable"):
        axis = int(axis)
        n = steps[axis]
        normal = tuple(float(i == axis) for i in range(3))
        for k in range(1, n):
            ctx.check_cancel()
            at = float(lo[axis] + (hi[axis] - lo[axis]) * k / n)
            face = _face_at(points, triangles, axis, at)
            at = at if face is None else face
            key = f"{ctx.feature}.cut[{len(cuts) + 1}]"
            next_parts = []
            for piece in parts:
                low, high = piece.bbox()
                if at <= low[axis] + FIT_TOL_MM or at >= high[axis] - FIT_TOL_MM:
                    next_parts.append(piece)
                    continue
                temp = f"{ctx.feature}_plane{len(cuts) + 1}"
                while piece.names.ids(f"{temp}.cut"):
                    temp += "_"
                above, below = piece.split_plane(normal, at, feature=temp)
                for side in (below, above):
                    side = side if face is None else _without_films(side, axis)
                    table = side.names.copy()
                    ids = table.ids(f"{temp}.cut")
                    if ids:
                        table.add(key, ids)
                    next_parts.append(side.evolve(names=table))
            if len(next_parts) > len(parts):
                cuts.append([key, _AXES[axis], at])
            parts = next_parts
    return parts, cuts


def _fit(ctx: Ctx, model: MeshModel, bed: Sequence[float]) -> tuple[list[MeshModel], list[list[Any]], list[float]]:
    lo, hi = np.asarray(model.bbox())
    for attempt, plan in enumerate(_plans(hi - lo, bed)):
        if attempt >= 256:
            break
        parts, cuts = _partition(ctx, model, plan)
        turns = []
        for piece in parts:
            degrees = _turn(piece, bed)
            if degrees is None:
                break
            turns.append(degrees)
        if len(turns) == len(parts):
            return parts, cuts, turns
    raise CadError(
        "E_TOO_LARGE",
        "no feasible rectangular grid within 128 parts and 256 trials",
        "reorient the input, split a subassembly first or choose a larger bed",
        param="printer",
    )


def _caps(part: MeshModel, name: str, axis: int) -> list[Any]:
    """The cut face of every solid body of a piece, projected along the axis: the union of its cap triangles, so a hole
    through the face stays excluded."""
    import shapely

    ids = part.names.ids(name)
    if not ids:
        return []
    faces = []
    for body in part.decompose() if part.bodies() > 1 else [part]:
        v, t, l = body.arrays()
        mask = np.isin(l, ids)
        if mask.any():
            faces.append(shapely.union_all(shapely.polygons(np.delete(v, axis, axis=1)[t[mask]])))
    return faces


def _quarters(face: Any) -> list[tuple[float, float]]:
    """The points at a quarter and three quarters of a face's longer side, when both lie on it."""
    from shapely import Point

    x0, y0, x1, y1 = face.bounds
    x, y = (x0 + x1) / 2, (y0 + y1) / 2
    if x1 - x0 >= y1 - y0:
        pair = [(x0 + (x1 - x0) * share, y) for share in (0.25, 0.75)]
    else:
        pair = [(x, y0 + (y1 - y0) * share) for share in (0.25, 0.75)]
    return pair if all(face.covers(Point(p)) for p in pair) else []


class _Near:
    """A piece within `reach` of a cut: all of it that a dowel can touch."""

    def __init__(self, part: MeshModel, axis: int, at: float, reach: float, above: bool) -> None:
        self.solid = _slab(part, axis, at, reach + 1.0)
        self.axis = axis
        self.ends = (at + FILM_MM, at + reach - FILM_MM) if above else (at - reach + FILM_MM, at - FILM_MM)

    @cached_property
    def gaps(self) -> Any:
        """Where the piece is not solid all the way from the cut to its reach, seen along the axis."""
        import shapely

        lo, hi = np.reshape(self.solid.bounding_box(), (2, 3))
        lo[self.axis], hi[self.axis] = self.ends
        empty = manifold3d.Manifold.cube(tuple(hi - lo)).translate(tuple(lo)) - self.solid
        found = []
        for shadow in empty.transform(_UPRIGHT[self.axis]).project().decompose():  # an outline and its holes
            rings = [shapely.Polygon(ring).buffer(0) for ring in shadow.to_polygons()]
            outline, *holes = sorted(rings, key=lambda ring: -ring.area)
            found.append(outline.difference(shapely.union_all(holes)))
        return shapely.union_all(found)


def _widest(area: Any) -> tuple[float, np.ndarray]:
    """The two points of an area that lie farthest apart, and their distance."""
    import shapely

    corners = shapely.get_coordinates(area.convex_hull.simplify(0.01))  # a round outline has very many
    apart = np.round(np.linalg.norm(corners[:, None] - corners, axis=2), 6)
    pair = np.unravel_index(np.argmax(apart), apart.shape)
    return float(apart[pair]), corners[list(pair)]


def _spots(
    contact: Any, radius: float, fits: Callable[[Sequence[float]], bool], pieces: Sequence[_Near]
) -> list[tuple[float, float]]:
    """Centres of the dowels of one joint (module docstring), at least `radius` from the border of its room: two, or one
    when no second one fits, or none."""
    import shapely

    faces = [f for f in shapely.get_parts(contact.buffer(-radius)) if f.area > 0]
    if not faces:
        return []
    if len(faces) == 1:
        pair = _quarters(faces[0])
        if len(pair) == 2 and math.dist(*pair) >= 2 * radius and all(fits(p) for p in pair):
            return pair
    solid = contact
    for piece in pieces:
        solid = solid.difference(piece.gaps)
    # a little less, for the chords that stand for arcs here and for places rounded to 0.001 mm
    room = solid.buffer(-1.0013 * radius - 1e-3)
    if room.is_empty:
        return []
    widest, _ = _widest(room)
    least = max(2 * radius, SPREAD * widest) if widest >= 2 * radius else 0.0
    x0, y0, x1, y1 = room.bounds
    low, high = 0.0, min(x1 - x0, y1 - y0) / 2
    for _ in range(14):  # the deepest part of the room in which two points still lie `least` apart
        middle = (low + high) / 2
        inner = room.buffer(low - middle)
        if inner.is_empty or _widest(inner)[0] < least:
            high = middle
        else:
            low, room = middle, inner
    if least:
        places = _widest(room)[1]
    else:
        largest = max(shapely.get_parts(room), key=lambda part: part.area)
        centre = largest.centroid if largest.covers(largest.centroid) else largest.representative_point()
        places = shapely.get_coordinates(centre)
    return [(float(x), float(y)) for x, y in np.round(places, 3) + 0.0 if fits((x, y))]


def _cylinder(axis: int, centre: Sequence[float], r: float, half: float) -> Any:
    cylinder = manifold3d.Manifold.cylinder(2 * half, r, r, 48, center=True)
    orientation = ((0, 90, 0), (-90, 0, 0), (0, 0, 0))[axis]
    return cylinder.rotate(orientation).translate(tuple(centre))


def _on_cut(xy: Sequence[float], axis: int, at: float) -> list[float]:
    point = [float(c) for c in xy]
    point.insert(axis, at)
    return point


def _where(contact: Any, axis: int, at: float) -> str:
    """A point of a joint, for messages."""
    middle = contact.representative_point().coords[0]
    return "(" + ", ".join(f"{round(c, 1) + 0.0:.1f}" for c in _on_cut(middle, axis, at)) + ")"


def _slab(part: MeshModel, axis: int, at: float, reach: float) -> Any:
    """The part of a piece within `reach` of the cut."""
    lo, hi = (np.array(corner, dtype=float) for corner in part.bbox())
    lo, hi = lo - 1.0, hi + 1.0
    lo[axis], hi[axis] = at - reach, at + reach
    return part.manifold ^ manifold3d.Manifold.cube(tuple(hi - lo)).translate(tuple(lo))


def _joined(model: MeshModel, axis: int, at: float) -> bool:
    """Whether a cut parts any material. One that runs through the gap between separate solids leaves nothing to glue."""
    hair = 1e-3
    bodies = [np.reshape(body.bounding_box(), (2, 3)) for body in _slab(model, axis, at, hair).decompose()]
    return any(hi[axis] - lo[axis] > 1.9 * hair for lo, hi in bodies)


def _holds(slabs: Sequence[Any], axis: int, at: float, r: float, half: float, xy: Sequence[float]) -> bool:
    """Whether both pieces fill their half of a cylinder round the cut's point xy."""
    room = _cylinder(axis, _on_cut(xy, axis, at), r, half)
    return all(math.isclose((room ^ slab).volume(), room.volume() / 2, rel_tol=1e-7) for slab in slabs)


def _listed(items: Sequence[str]) -> str:
    """The first items of a warning, and how many more there are."""
    more = f" and {len(items) - 3} more" if len(items) > 3 else ""
    return "; ".join(items[:3]) + more


def _drill(
    ctx: Ctx, model: MeshModel, parts: list[MeshModel], cuts: list[list[Any]], diameter: float, gap: float
) -> tuple[dict[str, MeshModel], list[list[Any]]]:
    """Full-depth clearance cylinders must fit both pieces, including a remaining wall allowance. Every joint gets two
    dowels and a warning names those with fewer. A cut through material that ends without any dowel is an error."""
    pins: dict[str, MeshModel] = {}
    rows: list[list[Any]] = []
    single, bare = [], []
    r = diameter / 2 + gap
    depth = 1.5 * diameter
    wall = max(0.6, diameter / 4)
    for name, letter, at in cuts:
        axis = _AXES.index(letter)
        faces = [_caps(p, name, axis) for p in parts]
        # the middle of a piece tells its side of the cut: its own end lies on the cut, a rounding error above or below
        above = [sum(corner[axis] for corner in p.bbox()) / 2 > at for p in parts]
        near: dict[int, _Near] = {}
        tools: dict[int, list[MeshModel]] = {}
        unjoined = []
        for i, j in itertools.combinations(range(len(parts)), 2):
            if above[i] == above[j]:
                continue
            joints = [a.intersection(b).buffer(0) for a in faces[i] for b in faces[j]]  # without edges they share
            joints = [contact for contact in joints if contact.area > CONTACT_MM2]
            if not joints:
                continue
            ctx.check_cancel()
            for k in (i, j):
                if k not in near:
                    near[k] = _Near(parts[k], axis, at, depth + wall, above[k])
            fits = partial(_holds, (near[i].solid, near[j].solid), axis, at, r + wall, depth + wall)
            for contact in joints:
                places = _spots(contact, r + wall, fits, (near[i], near[j]))
                where = f"between part{i + 1} and part{j + 1} at {_where(contact, axis, at)}"
                if not places:
                    unjoined.append((contact.area, where))
                elif len(places) == 1:
                    single.append(f"{name} {where}")
                for xy in places:
                    center = _on_cut(xy, axis, at)
                    pin_name = f"pin{len(pins) + 1}"
                    hole = _cylinder(axis, center, r, depth)
                    tool = MeshModel.from_manifold(hole, feature=ctx.feature, role="socket")
                    for k in (i, j):
                        tools.setdefault(k, []).append(tool)
                    length = 2 * depth - min(diameter / 5, 0.4)
                    pin = manifold3d.Manifold.cylinder(length, diameter / 2, diameter / 2, 48)
                    pins[pin_name] = MeshModel.from_manifold(pin, feature=pin_name, role="pin")
                    ends = [f"part{i + 1}", f"part{j + 1}"]
                    rows.append([pin_name, *ends, letter, center, diameter, length, depth, gap])
        for k, holes in tools.items():  # all at once: hundreds of loose bodies need hundreds of holes
            before = parts[k].volume_mm3()
            parts[k] = parts[k].boolean(holes, "cut", feature=ctx.feature, ctx=ctx)
            half = math.fsum(tool.volume_mm3() for tool in holes) / 2
            if not math.isclose(before - parts[k].volume_mm3(), half, rel_tol=1e-6):
                raise CadError("E_GEOM_OP_FAILED", "dowel hole is incomplete", "use smaller dowels or joint=flat")
        if tools:
            bare += [(area, f"{name} {where}") for area, where in unjoined]
        elif unjoined:
            raise CadError(
                "E_GEOM_OP_FAILED",
                f"{name} has no safe dowel location {max(unjoined)[1]}",
                "use smaller dowel_mm, a different orientation or joint=flat",
                param="joint",
            )
        elif _joined(model, axis, at):
            raise CadError("E_GEOM_OP_FAILED", f"{name} got no dowel", "use joint=flat", param="joint")
    if bare:
        largest = [where for _, where in sorted(bare, key=lambda joint: -joint[0])]
        ctx.warn("W_PRINT_NO_DOWEL", f"no room for a {diameter:g} mm dowel in {_listed(largest)}: joined without one")
    if single:
        ctx.warn("W_PRINT_ONE_DOWEL", f"only one {diameter:g} mm dowel fits in {_listed(single)}: the joint can turn")
    return pins, rows


def split(
    ctx: Ctx, model: MeshModel, bed: Sequence[float], joint: str, diameter: float, gap: float
) -> tuple[dict[str, MeshModel], dict[str, Any]]:
    if joint == "dowel" and gap >= diameter / 2:
        raise CadError(
            "E_PARAM_RANGE",
            "clearance exceeds the pin radius",
            "choose a smaller radial clearance_mm",
            param="clearance_mm",
        )
    parts, cuts, turns = _fit(ctx, model, bed)
    input_volume = model.volume_mm3()
    before = math.fsum(p.volume_mm3() for p in parts)
    if not math.isclose(before, input_volume, rel_tol=1e-7):
        raise CadError("E_GEOM_OP_FAILED", "the split lost material", "repair the input or change its orientation")
    pins, holes = _drill(ctx, model, parts, cuts, diameter, gap) if joint == "dowel" else ({}, [])
    models = {f"part{i + 1}": piece for i, piece in enumerate(parts)}
    bodies = [piece.bodies() for piece in parts]
    if cuts and max(bodies) > 1:
        loose = [f"{name} is {n} separate bodies" for name, n in zip(models, bodies) if n > 1]
        ctx.warn("W_PRINT_LOOSE_BODIES", _listed(loose))
    rows = []
    for (name, piece), angle in zip(models.items(), turns):
        position = place_points(piece.arrays()[0], bed, angle)
        if not position.fits:
            raise CadError("E_GEOM_OP_FAILED", "a final piece exceeds the bed", "choose a larger bed")
        dims = np.subtract(position.bbox_max, position.bbox_min)
        rows.append([name, angle, dims.tolist(), piece.volume_mm3()])
    for name, pin in pins.items():
        if _turn(pin, bed) is None:
            raise CadError("E_GEOM_OP_FAILED", f"{name} exceeds the bed", "try smaller dowels", param="dowel_mm")
    total = math.fsum(p.volume_mm3() for p in parts)
    data = {
        "parts": len(parts),
        "volume_mm3": total,
        "input_volume_mm3": input_volume,
        "socket_volume_mm3": max(0.0, before - total),
        "cuts": {"cols": ["name", "axis", "position_mm"], "rows": cuts},
        "pieces": {"cols": ["model", "rotate_deg", "size_mm", "volume_mm3"], "rows": rows},
        "bodies": bodies,
        "pins": {
            "cols": [
                "model",
                "part_a",
                "part_b",
                "axis",
                "center_mm",
                "diameter_mm",
                "length_mm",
                "hole_depth_mm",
                "clearance_mm",
            ],
            "rows": holes,
        },
    }
    return {**models, **pins}, data
