"""Signed distance functions of the sculpt parts (sdf.sculpt), negative inside, all in mm on broadcastable numpy
arrays x, y, z; smooth blends and the curve and polygon helpers they use.

Exact distances: sphere, capsule (round cone between two radii), capped cone, box (rotated, rounded), torus,
revolved and extruded polygons, half-spaces. Ellipsoids use the bound k0 (k0 - 1) / k1 (exact on the axes, a
lower bound elsewhere); scaled parts (flat spikes) multiply by the smallest scale (a lower bound). Blends are the
polynomial smooth minimum smin(a, b, k) = min(a, b) - h^2 k / 4 with h = max(k - |a - b|, 0) / k, which adds at
most k / 4 where two parts meet; smax(a, b, k) = -smin(-a, -b, k).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from typing import Any

import numpy as np

__all__ = [
    "Box",
    "Capsule",
    "Cone",
    "Ellipsoid",
    "Group",
    "HalfSpace",
    "Plate",
    "Revolve",
    "Scaled",
    "Shape",
    "Sphere",
    "Torus",
    "catmull_rom",
    "frame",
    "polygon_sdf",
    "resample",
    "rotation_xyz",
    "smax",
    "smin",
]

BIG = 1.0e6


def smin(a: Any, b: Any, k: float) -> Any:
    """Polynomial smooth minimum (k = 0: min)."""
    if k <= 0.0:
        return np.minimum(a, b)
    h = np.maximum(k - np.abs(a - b), 0.0) / k
    return np.minimum(a, b) - h * h * (k * 0.25)


def smax(a: Any, b: Any, k: float) -> Any:
    """Polynomial smooth maximum."""
    return -smin(-a, -b, k)


def _unit(v: Sequence[float]) -> np.ndarray:
    a = np.asarray(v, dtype=np.float64).reshape(3)
    n = float(np.linalg.norm(a))
    if not n > 0:
        raise ValueError("a direction has no length")
    return a / n


def rotation_xyz(deg: Sequence[float]) -> np.ndarray:
    """3x3 rotation of extrinsic angles about x, then y, then z (degrees); columns are the local axes."""
    ax, ay, az = (math.radians(float(d)) for d in deg)
    cx, sx, cy, sy, cz, sz = math.cos(ax), math.sin(ax), math.cos(ay), math.sin(ay), math.cos(az), math.sin(az)
    rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return rz @ ry @ rx


def frame(forward: Sequence[float], up: Sequence[float] = (0.0, 0.0, 1.0)) -> np.ndarray:
    """An orthonormal frame as a 3x3 matrix: column 0 points along `forward`, column 2 is the unit vector nearest
    to `up` that is perpendicular to it, column 1 completes a right-handed set."""
    x = _unit(forward)
    y = np.cross(np.asarray(up, dtype=np.float64), x)
    if np.linalg.norm(y) < 1e-9:
        y = np.cross((0.0, 1.0, 0.0) if abs(x[1]) < 0.9 else (1.0, 0.0, 0.0), x)
    y = y / np.linalg.norm(y)
    return np.column_stack((x, y, np.cross(x, y)))


def _to_local(x: Any, y: Any, z: Any, centre: np.ndarray, rot: np.ndarray) -> tuple[Any, Any, Any]:
    dx, dy, dz = x - centre[0], y - centre[1], z - centre[2]
    r = rot
    return (
        r[0, 0] * dx + r[1, 0] * dy + r[2, 0] * dz,
        r[0, 1] * dx + r[1, 1] * dy + r[2, 1] * dz,
        r[0, 2] * dx + r[1, 2] * dy + r[2, 2] * dz,
    )


def catmull_rom(points: np.ndarray, samples: int = 24) -> tuple[np.ndarray, np.ndarray]:
    """Dense samples of the centripetal Catmull-Rom spline that interpolates `points`, with the knot parameter of
    every sample (point k sits at parameter k); a reflected extra point at each end supplies the end tangents."""
    p = np.asarray(points, dtype=np.float64)
    ext = np.vstack((2 * p[0] - p[1], p, 2 * p[-1] - p[-2]))
    out, knots = [], []
    for i in range(len(p) - 1):
        p0, p1, p2, p3 = ext[i : i + 4]
        t0 = 0.0
        t1 = t0 + max(float(np.linalg.norm(p1 - p0)), 1e-9) ** 0.5
        t2 = t1 + max(float(np.linalg.norm(p2 - p1)), 1e-9) ** 0.5
        t3 = t2 + max(float(np.linalg.norm(p3 - p2)), 1e-9) ** 0.5
        t = np.linspace(t1, t2, samples, endpoint=False)[:, None]
        a1 = (t1 - t) / (t1 - t0) * p0 + (t - t0) / (t1 - t0) * p1
        a2 = (t2 - t) / (t2 - t1) * p1 + (t - t1) / (t2 - t1) * p2
        a3 = (t3 - t) / (t3 - t2) * p2 + (t - t2) / (t3 - t2) * p3
        b1 = (t2 - t) / (t2 - t0) * a1 + (t - t0) / (t2 - t0) * a2
        b2 = (t3 - t) / (t3 - t1) * a2 + (t - t1) / (t3 - t1) * a3
        out.append((t2 - t) / (t2 - t1) * b1 + (t - t1) / (t2 - t1) * b2)
        knots.append(i + np.linspace(0.0, 1.0, samples, endpoint=False))
    out.append(p[-1][None])
    knots.append(np.array([len(p) - 1.0]))
    return np.vstack(out), np.concatenate(knots)


def resample(points: np.ndarray, spacing: float, smooth: bool = True) -> tuple[np.ndarray, np.ndarray]:
    """(samples spacing apart along the curve through the points, their knot parameters); smooth = Catmull-Rom,
    else straight segments."""
    p = np.asarray(points, dtype=np.float64)
    if smooth and len(p) > 2:
        dense, knots = catmull_rom(p)
    else:
        dense = np.vstack([np.linspace(a, b, 33)[:-1] for a, b in itertools.pairwise(p)] + [p[-1][None]])
        knots = np.concatenate([i + np.linspace(0, 1, 33)[:-1] for i in range(len(p) - 1)] + [[len(p) - 1.0]])
    seg = np.linalg.norm(np.diff(dense, axis=0), axis=1)
    along = np.concatenate(([0.0], np.cumsum(seg)))
    count = max(math.ceil(along[-1] / spacing), 1)
    s = np.linspace(0.0, along[-1], count + 1)
    return np.column_stack([np.interp(s, along, dense[:, i]) for i in range(3)]), np.interp(s, along, knots)


def polygon_sdf(px: Any, py: Any, poly: np.ndarray, skip: Any = None) -> Any:
    """2D signed distance to a closed polygon, negative in its interior by the even-odd rule. Edge i runs from
    vertex i - 1 to vertex i; an edge flagged in `skip` decides inside/outside but is not measured to (the parts of
    a revolved profile on the axis bound no surface)."""
    v = np.asarray(poly, dtype=np.float64)
    ignore = np.zeros(len(v), dtype=bool) if skip is None else np.asarray(skip, dtype=bool)
    first = int(np.flatnonzero(~ignore)[0]) if (~ignore).any() else 0
    d = (px - v[first, 0]) ** 2 + (py - v[first, 1]) ** 2
    sign = np.ones_like(d)
    for i in range(len(v)):
        j = i - 1
        vix, viy = float(v[i, 0]), float(v[i, 1])
        ex, ey = float(v[j, 0] - vix), float(v[j, 1] - viy)
        ee = ex * ex + ey * ey
        if ee == 0.0:
            continue
        wx, wy = px - vix, py - viy
        if not ignore[i]:
            t = np.clip((wx * ex + wy * ey) / ee, 0.0, 1.0)
            bx, by = wx - ex * t, wy - ey * t
            d = np.minimum(d, bx * bx + by * by)
        c1 = py >= viy
        c2 = py < float(v[j, 1])
        c3 = ex * wy > ey * wx
        sign = np.where((c1 & c2 & c3) | (~c1 & ~c2 & ~c3), -sign, sign)
    return sign * np.sqrt(d)


class Shape:
    """A solid given by its signed distance (negative inside) and an axis-aligned box that contains it."""

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        raise NotImplementedError

    def sdf(self, x: Any, y: Any, z: Any) -> Any:
        raise NotImplementedError


class Sphere(Shape):
    def __init__(self, centre: Sequence[float], r: float) -> None:
        self.c = np.asarray(centre, dtype=np.float64)
        self.r = float(r)

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        return self.c - self.r, self.c + self.r

    def sdf(self, x: Any, y: Any, z: Any) -> Any:
        c = self.c
        return np.sqrt((x - c[0]) ** 2 + (y - c[1]) ** 2 + (z - c[2]) ** 2) - self.r


class Ellipsoid(Shape):
    def __init__(self, centre: Sequence[float], radii: Sequence[float], rot: np.ndarray | None = None) -> None:
        self.c = np.asarray(centre, dtype=np.float64)
        self.r = np.asarray(radii, dtype=np.float64)
        self.rot = np.eye(3) if rot is None else np.asarray(rot, dtype=np.float64)

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        half = np.sqrt(((self.rot * self.r[None, :]) ** 2).sum(axis=1))
        return self.c - half, self.c + half

    def sdf(self, x: Any, y: Any, z: Any) -> Any:
        lx, ly, lz = _to_local(x, y, z, self.c, self.rot)
        a, b, c = (float(v) for v in self.r)
        k0 = np.sqrt((lx / a) ** 2 + (ly / b) ** 2 + (lz / c) ** 2)
        k1 = np.sqrt((lx / (a * a)) ** 2 + (ly / (b * b)) ** 2 + (lz / (c * c)) ** 2)
        return np.where(k1 > 1e-12, k0 * (k0 - 1.0) / np.maximum(k1, 1e-12), -min(a, b, c))


class Capsule(Shape):
    """Two spheres (ra at a, rb at b) joined by their tangent cone."""

    def __init__(self, a: Sequence[float], b: Sequence[float], ra: float, rb: float | None = None) -> None:
        self.a = np.asarray(a, dtype=np.float64)
        self.b = np.asarray(b, dtype=np.float64)
        self.ra = float(ra)
        self.rb = float(ra if rb is None else rb)

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        return np.minimum(self.a - self.ra, self.b - self.rb), np.maximum(self.a + self.ra, self.b + self.rb)

    def sdf(self, x: Any, y: Any, z: Any) -> Any:
        a, b, r1, r2 = self.a, self.b, self.ra, self.rb
        ba = b - a
        l2 = float(ba @ ba)
        rr = r1 - r2
        if l2 < 1e-12 or rr * rr >= l2:  # one sphere contains the other
            c, r = (a, r1) if r1 >= r2 else (b, r2)
            return np.sqrt((x - c[0]) ** 2 + (y - c[1]) ** 2 + (z - c[2]) ** 2) - r
        a2 = l2 - rr * rr
        il2 = 1.0 / l2
        bx, by, bz = (float(v) for v in ba)
        px, py, pz = x - a[0], y - a[1], z - a[2]
        yv = px * bx + py * by + pz * bz
        zv = yv - l2
        qx, qy, qz = px * l2 - bx * yv, py * l2 - by * yv, pz * l2 - bz * yv
        x2 = qx * qx + qy * qy + qz * qz
        y2 = yv * yv * l2
        z2 = zv * zv * l2
        k = math.copysign(1.0, rr) * rr * rr * x2
        d_b = np.sqrt(x2 + z2) * il2 - r2
        d_a = np.sqrt(x2 + y2) * il2 - r1
        d_side = (np.sqrt(x2 * a2 * il2) + yv * rr) * il2 - r1
        return np.where(np.sign(zv) * a2 * z2 > k, d_b, np.where(np.sign(yv) * a2 * y2 < k, d_a, d_side))


class Cone(Shape):
    """A capped cone (flat ends) from radius ra at a to rb at b."""

    def __init__(self, a: Sequence[float], b: Sequence[float], ra: float, rb: float) -> None:
        self.a = np.asarray(a, dtype=np.float64)
        self.b = np.asarray(b, dtype=np.float64)
        self.ra, self.rb = float(ra), float(rb)

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        r = max(self.ra, self.rb)
        return np.minimum(self.a, self.b) - r, np.maximum(self.a, self.b) + r

    def sdf(self, x: Any, y: Any, z: Any) -> Any:
        a, b, ra, rb = self.a, self.b, self.ra, self.rb
        rba = rb - ra
        ba = b - a
        baba = float(ba @ ba)
        px, py, pz = x - a[0], y - a[1], z - a[2]
        papa = px * px + py * py + pz * pz
        paba = (px * ba[0] + py * ba[1] + pz * ba[2]) / baba
        xr = np.sqrt(np.maximum(papa - paba * paba * baba, 0.0))
        cax = np.maximum(0.0, xr - np.where(paba < 0.5, ra, rb))
        cay = np.abs(paba - 0.5) - 0.5
        k = rba * rba + baba
        f = np.clip((rba * (xr - ra) + paba * baba) / k, 0.0, 1.0)
        cbx = xr - ra - f * rba
        cby = paba - f
        s = np.where((cbx < 0.0) & (cay < 0.0), -1.0, 1.0)
        return s * np.sqrt(np.minimum(cax * cax + cay * cay * baba, cbx * cbx + cby * cby * baba))


class Box(Shape):
    def __init__(
        self, centre: Sequence[float], size: Sequence[float], rot: np.ndarray | None = None, round_mm: float = 0.0
    ) -> None:
        self.c = np.asarray(centre, dtype=np.float64)
        self.h = np.asarray(size, dtype=np.float64) / 2.0
        self.rot = np.eye(3) if rot is None else np.asarray(rot, dtype=np.float64)
        self.round = float(round_mm)

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        half = np.abs(self.rot) @ self.h
        return self.c - half, self.c + half

    def sdf(self, x: Any, y: Any, z: Any) -> Any:
        lx, ly, lz = _to_local(x, y, z, self.c, self.rot)
        r = self.round
        qx = np.abs(lx) - (self.h[0] - r)
        qy = np.abs(ly) - (self.h[1] - r)
        qz = np.abs(lz) - (self.h[2] - r)
        outside = np.sqrt(np.maximum(qx, 0) ** 2 + np.maximum(qy, 0) ** 2 + np.maximum(qz, 0) ** 2)
        return outside + np.minimum(np.maximum(qx, np.maximum(qy, qz)), 0.0) - r


class Torus(Shape):
    def __init__(self, centre: Sequence[float], major: float, minor: float, axis: Sequence[float]) -> None:
        self.c = np.asarray(centre, dtype=np.float64)
        self.big, self.small = float(major), float(minor)
        a = _unit(axis)
        px = _perpendicular(a)
        self.rot = np.column_stack((px, np.cross(a, px), a))  # local z along the axis

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        n = self.rot[:, 2]
        reach = self.big * np.sqrt(np.maximum(1.0 - n * n, 0.0)) + self.small
        return self.c - reach, self.c + reach

    def sdf(self, x: Any, y: Any, z: Any) -> Any:
        lx, ly, lz = _to_local(x, y, z, self.c, self.rot)
        q = np.sqrt(lx * lx + ly * ly) - self.big
        return np.sqrt(q * q + lz * lz) - self.small


def _perpendicular(axis: Sequence[float]) -> np.ndarray:
    a = _unit(axis)
    helper = np.array([1.0, 0.0, 0.0]) if abs(a[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    p = helper - (helper @ a) * a
    return p / np.linalg.norm(p)


class Revolve(Shape):
    """A closed (r, z) profile turned about the vertical axis through (cx, cy); profile edges on the axis (r = 0) bound
    the profile but are not surface, so distances inside near the axis are exact."""

    def __init__(self, centre: Sequence[float], profile: np.ndarray) -> None:
        self.cx, self.cy = float(centre[0]), float(centre[1])
        self.profile = np.asarray(profile, dtype=np.float64)

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        r = float(self.profile[:, 0].max())
        lo = np.array([self.cx - r, self.cy - r, self.profile[:, 1].min()])
        hi = np.array([self.cx + r, self.cy + r, self.profile[:, 1].max()])
        return lo, hi

    def sdf(self, x: Any, y: Any, z: Any) -> Any:
        radial = np.sqrt((x - self.cx) ** 2 + (y - self.cy) ** 2)
        prof = self.profile
        on_axis = np.abs(prof[:, 0]) <= 1e-12 * max(1.0, float(np.abs(prof).max()))
        skip = on_axis & np.roll(on_axis, 1)  # edge i (vertex i - 1 to i) lies on the axis: not a surface
        return polygon_sdf(*np.broadcast_arrays(radial, z), prof, skip)


class Plate(Shape):
    """A membrane of the outline (u, v points) in the plane through origin spanned by u and v, of full thickness t,
    with rounded edges."""

    def __init__(self, origin: Sequence[float], u: Sequence[float], v: Sequence[float], outline: Any, t: float) -> None:
        self.o = np.asarray(origin, dtype=np.float64)
        self.u = _unit(u)
        vv = np.asarray(v, dtype=np.float64) - self.u * float(np.asarray(v, dtype=np.float64) @ self.u)
        self.v = _unit(vv)
        self.n = np.cross(self.u, self.v)
        self.poly = np.asarray(outline, dtype=np.float64)
        self.t = float(t)

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        pts = np.array([self.o + self.u * a + self.v * b for a, b in self.poly])
        grow = np.abs(self.n) * self.t / 2.0
        return pts.min(axis=0) - grow, pts.max(axis=0) + grow

    def sdf(self, x: Any, y: Any, z: Any) -> Any:
        dx, dy, dz = x - self.o[0], y - self.o[1], z - self.o[2]
        pu = self.u[0] * dx + self.u[1] * dy + self.u[2] * dz
        pv = self.v[0] * dx + self.v[1] * dy + self.v[2] * dz
        pw = self.n[0] * dx + self.n[1] * dy + self.n[2] * dz
        pu, pv, pw = np.broadcast_arrays(pu, pv, pw)
        r = self.t / 2.0
        q = polygon_sdf(pu, pv, self.poly) + r
        w = np.abs(pw)
        return np.where(q > 0, np.sqrt(np.maximum(q, 0.0) ** 2 + w * w), np.maximum(q, w)) - r


class Scaled(Shape):
    """A part built around the origin, stretched by the factors `scale` along the columns of `rot`, then moved to
    `centre` (the distance is multiplied by the smallest factor, so the zero level is exact)."""

    def __init__(self, part: Shape, centre: Sequence[float], rot: np.ndarray, scale: Sequence[float]) -> None:
        self.part = part
        self.c = np.asarray(centre, dtype=np.float64)
        self.rot = np.asarray(rot, dtype=np.float64)
        self.s = np.asarray(scale, dtype=np.float64)

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        lo, hi = self.part.bounds()
        corners = np.array([[a, b, c] for a in (lo[0], hi[0]) for b in (lo[1], hi[1]) for c in (lo[2], hi[2])])
        world = self.c + (corners * self.s) @ self.rot.T
        return world.min(axis=0), world.max(axis=0)

    def sdf(self, x: Any, y: Any, z: Any) -> Any:
        lx, ly, lz = _to_local(x, y, z, self.c, self.rot)
        return self.part.sdf(lx / self.s[0], ly / self.s[1], lz / self.s[2]) * float(self.s.min())


class HalfSpace(Shape):
    """The half of space behind a plane: points p with (p - point) . normal <= 0."""

    def __init__(self, point: Sequence[float], normal: Sequence[float]) -> None:
        self.p = np.asarray(point, dtype=np.float64)
        self.n = _unit(normal)

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        return np.full(3, -np.inf), np.full(3, np.inf)

    def sdf(self, x: Any, y: Any, z: Any) -> Any:
        return self.n[0] * (x - self.p[0]) + self.n[1] * (y - self.p[1]) + self.n[2] * (z - self.p[2])


class Group(Shape):
    """Parts united with a smooth blend k (tubes: a chain of capsules)."""

    def __init__(self, parts: Sequence[Shape], blend: float = 0.0) -> None:
        self.parts = list(parts)
        self.blend = float(blend)

    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        los, his = zip(*(p.bounds() for p in self.parts))
        return np.min(los, axis=0) - self.blend / 4, np.max(his, axis=0) + self.blend / 4

    def sdf(self, x: Any, y: Any, z: Any) -> Any:
        d = None
        for p in self.parts:
            e = p.sdf(x, y, z)
            d = e if d is None else smin(d, e, self.blend)
        return d
