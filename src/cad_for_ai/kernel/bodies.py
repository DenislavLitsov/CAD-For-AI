"""The bodies of a closed triangle mesh (section 8.2): what is material, what is a cavity, and what is wrong with them.

A mesh consists of shells: closed surfaces that share no vertex with another one. Files hold shells that are inside out,
there twice, overlap or lie in one another, and the plain sum of their volumes is then the volume of nothing. `judge`
applies the rule of the 3MF core specification and of slicers:

1. A shell that lies in no other one is the outside of a body and faces outwards. If it does not, it is turned round,
   together with what it holds when that is the wrong way round as well (a hollow part mirrored by its coordinates).
2. Material is where the winding number is positive then: a shell in the material that faces inwards is a cavity, one
   that faces outwards adds nothing, and bodies that overlap or are there twice count once. A room that lies in two
   bodies is empty only where the other one has a room as well.

A shell lies in another one only when all of it does. Its corners cannot tell (a bar between the legs of a U has all of
them in the legs), so the overlap of the two solids is calculated where their boxes overlap, a large body against many
small ones in a single boolean. Bodies that touch reach into each other by the rounding of a file or of a tessellation:
an overlap thinner than CONTACT_MM (less for small and thin bodies) is a contact, and leaves both as they are.

A body in the material of another one that has a colour or a material of its own is an inlay, such as the letters in a
two-colour plate. It stays, and its place is cut out of the body around it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Vec3
from cad_for_ai.kernel import guards
from cad_for_ai.kernel.mesh import INVALID_FIX, PROP_GROUPS, _build, _canonical_merge, _face_ids
from cad_for_ai.kernel.weld import KERNEL, rounding

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.mesh import MeshModel

__all__ = [
    "CONTACT_MM",
    "Bodies",
    "Fault",
    "Paint",
    "each",
    "edge_table",
    "judge",
    "judge_arrays",
    "judge_model",
    "orient",
    "put_right",
    "say",
    "shells",
    "warn_faults",
    "without_crumbs",
]

CONTACT_MM = 0.01  # a thinner overlap is a contact (the default chord tolerance of tessellated faces)
_NOTHING_MM = 1e-6  # a body that is thinner encloses nothing
_QUOTED = 3  # a warning names so many bodies of a kind

Kind = Literal["inside_out", "copy", "overlap", "buried", "inlay", "cavities", "open", "void", "flat", "unsure"]


@dataclass(frozen=True)
class Fault:
    """What is wrong with one body, or with a group of bodies that overlap."""

    kind: Kind
    volumes_mm3: tuple[float, ...]  # what the bodies enclose
    at_mm: Vec3  # the middle of the body; of the largest overlap of a group
    tris: int  # their triangles
    common_mm3: float | None = None  # of a group: the volume of that overlap


@dataclass(frozen=True)
class Bodies:
    """What `judge` found: the valid solid, the volume of all shells added up with their signs, the faults, whether the
    solid is another one than the mesh, whether no shell encloses anything, which triangles of the mesh (as to_mesh64
    lists them) had to be turned round, the number of separate pieces of material and that of the cavities in them, and
    the body that each shell of the mesh belongs to (a cavity: the one around it)."""

    solid: manifold3d.Manifold
    sum_mm3: float
    faults: tuple[Fault, ...] = ()
    changed: bool = False
    empty: bool = False
    turned: np.ndarray | None = None
    pieces: int = 1
    cavities: int = 0
    body_of: tuple[int, ...] = (0,)

    @property
    def volume_mm3(self) -> float:
        """The volume of the material."""
        return float(self.solid.volume())


class Paint(NamedTuple):
    """What a body may look different by: the material of each label, the columns of the vertices that hold a colour."""

    material: Callable[[np.ndarray], np.ndarray]
    colour: Sequence[int] = ()


# --- shells ----------------------------------------------------------------------------------------------------------


def _connected(tris: np.ndarray, n_verts: int) -> tuple[int, np.ndarray]:
    """(number of shells, shell of each triangle): triangles that share vertices."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    a, b, c = tris.T
    links = (np.ones(2 * len(tris), dtype=np.int8), (np.concatenate([a, b]), np.concatenate([b, c])))
    _, group = connected_components(coo_matrix(links, shape=(n_verts, n_verts)), directed=False)
    used = np.zeros(int(group.max()) + 1, dtype=bool)  # vertices without triangles are groups of their own
    used[group[a]] = True
    return int(used.sum()), (np.cumsum(used) - 1)[group[a]]


def shells(tris: np.ndarray, n_verts: int) -> np.ndarray:
    """The shell of each triangle of a closed mesh (MeshModel.arrays()), counted from 0."""
    return _connected(np.asarray(tris, dtype=np.int64), n_verts)[1]


class _Solids:
    """What the shells of a mesh enclose. Each is seen from a point of its own, so that nothing depends on where it
    lies."""

    def __init__(self, verts: np.ndarray, tris: np.ndarray, shell: np.ndarray, n: int) -> None:
        self.shell, self.n = shell, n
        first = np.empty(n, dtype=np.int64)
        first[shell[::-1]] = tris[::-1, 0]
        of = np.zeros(len(verts), dtype=np.int64)
        of[tris] = shell[:, None]
        self.origin = verts[first, :3]
        x, y, z = (verts[:, k] - verts[first, k][of] for k in range(3))
        self.corners = (ax, ay, az), (bx, by, bz), (cx, cy, cz) = tuple((x[i], y[i], z[i]) for i in tris.T)
        self.six = ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx)
        self.volume = self._sum(self.six) / 6.0  # signed

    def _sum(self, of_triangles: np.ndarray) -> np.ndarray:
        return np.bincount(self.shell, weights=of_triangles, minlength=self.n)

    def area(self) -> tuple[np.ndarray, np.ndarray]:
        """(area, the areas seen along x, y and z): moving the corners by up to d changes the volume by up to seen @
        d."""
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = self.corners
        ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
        across = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        x, y, z = across
        return self._sum(np.sqrt(x * x + y * y + z * z)) / 2.0, np.column_stack(
            [self._sum(np.abs(a)) / 2.0 for a in across]
        )

    def moment(self) -> np.ndarray:
        """Each volume times the way to its middle, from the point that it is seen from."""
        return np.column_stack([self._sum(self.six * (a + b + c)) / 24.0 for a, b, c in zip(*self.corners)])

    def centre(self) -> np.ndarray:
        """The middle of each volume."""
        safe = np.where(np.abs(self.volume) > 0, self.volume, np.inf)
        return self.origin + self.moment() / safe[:, None]


# property vertices, triangles, labels, merged vertices: from, to
_Arrays = tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]
_Overlap = tuple[float, Vec3]  # its volume and its middle
_Crossing = tuple[tuple[int, int], _Overlap]  # two shells and what they share


class _Shells:
    """The shells of a mesh, numbered by their place, so that nothing depends on the order of the triangles. What only
    shells that overlap or are wrong need is made when it is asked for: most meshes have none."""

    def __init__(self, mesh: Any) -> None:
        root = _canonical_merge(mesh)
        tris = np.asarray(mesh.tri_verts, dtype=np.int64)
        verts = np.asarray(mesh.vert_properties, dtype=np.float64)
        self.n, shell = _connected(root[tris], len(verts))
        if self.n == 1:
            return
        self._solids = _Solids(verts, tris, shell, self.n)
        volume, (area, seen) = self._solids.volume, self._solids.area()
        of = np.full(len(verts), self.n, dtype=np.int64)
        of[root[tris]] = shell[:, None]
        of = of[root]  # the shell of each vertex, n: of none
        by_shell = np.argsort(of, kind="stable")[: int((of < self.n).sum())]
        corners, count = verts[by_shell, :3], np.bincount(of[by_shell], minlength=self.n)
        begin = np.cumsum(count) - count
        lo, hi = (f.reduceat(corners, begin, axis=0) for f in (np.minimum, np.maximum))
        # twice the way from the middle to the farthest corner: the same however the shell is turned
        away = corners - np.repeat(np.add.reduceat(corners, begin, axis=0) / count[:, None], count, axis=0)
        size = 2.0 * np.sqrt(np.maximum.reduceat(np.einsum("ij,ij->i", away, away), begin))
        order = np.lexsort(np.column_stack([lo, hi, volume]).T[::-1])
        rank = np.append(np.argsort(order), self.n)
        self._mesh, self._order, self._of = mesh, order, rank[of]
        self.painted = verts.shape[1] > 3  # has colours, texture coordinates, ...
        self._looks: dict[int, tuple[frozenset[int], np.ndarray | None]] | None = None  # material, colour if only one
        self._shell = rank[shell]
        self.lo, self.hi = lo[order], hi[order]
        self.volume, self.area, self.seen = volume[order], area[order], seen[order]
        thick = _thickness(self.volume, self.area)
        self.contact = np.minimum.reduce([np.full(self.n, CONTACT_MM), 3e-3 * size[order], thick / 4.0])
        reach = np.maximum(np.abs(self.lo), np.abs(self.hi))
        self.off = rounding(verts[:, :3], reach)  # what the corners of each shell may be off along x, y and z
        self.flat = _encloses_nothing(self.volume, self.area, self.seen, self.off)
        # A room and a body beside it that a file has tied together: it encloses as much as it leaves empty, in two places.
        self.tied = np.zeros(self.n, dtype=bool)
        if self.flat.any():
            moment = np.linalg.norm(self._solids.moment(), axis=1)[order]
            least = (self.seen * self.off).sum(axis=1) + _NOTHING_MM * self.area
            self.tied = self.flat & (moment > 2.0 * size[order] * least)
        self.least = KERNEL * float(reach.max())  # what the kernel can tell apart

    @cached_property
    def centre(self) -> np.ndarray:
        """The middle of each shell; that of its box for one without a volume."""
        return np.where(self.flat[:, None], (self.lo + self.hi) / 2.0, self._solids.centre()[self._order])

    @cached_property
    def _by_shell(self) -> tuple[np.ndarray, np.ndarray]:
        """(the triangles of the mesh shell by shell, where those of each shell begin)."""
        return np.argsort(self._shell, kind="stable"), _begins(self._shell, self.n)

    def rows(self, i: int) -> np.ndarray:
        """The triangles of the mesh that make up shell i."""
        row, t0 = self._by_shell
        return row[t0[i] : t0[i + 1]]

    @cached_property
    def _sorted(self) -> tuple[_Arrays, np.ndarray, np.ndarray]:
        """(the arrays of the mesh shell by shell, where the vertices and the merged vertices of each shell begin)."""
        verts, tris, labels, start, end = _arrays(self._mesh)
        of, row = self._of, self._by_shell[0]
        by_shell = np.argsort(of, kind="stable")[: int((of < self.n).sum())]
        place = np.zeros(len(verts), dtype=np.int64)
        place[by_shell] = np.arange(len(by_shell))
        merged = np.argsort(of[start], kind="stable")[: int((of[start] < self.n).sum())]
        arrays = verts[by_shell], place[tris[row]], labels[row], place[start[merged]], place[end[merged]]
        return arrays, _begins(of[by_shell], self.n), _begins(of[start[merged]], self.n)

    def part(self, i: int, facing: int, *, unite: bool = False) -> _Arrays:
        """Shell i alone, facing outwards (+1), inwards (-1) or as it is (0). For a union each triangle of a painted
        mesh is a face of its own (`labelled` undoes it): the kernel merges those of one flat face, and the picture on
        it would go."""
        (verts, tris, labels, start, end), v0, m0 = self._sorted
        v, t, m = (slice(x[i], x[i + 1]) for x in (v0, self._by_shell[1], m0))
        tri = tris[t] - v0[i]
        if facing and (self.volume[i] > 0) != (facing > 0):
            tri = tri[:, ::-1]
        own = np.arange(t.start + 1, t.stop + 1) if unite and self.painted else labels[t]
        return verts[v], tri, own, start[m] - v0[i], end[m] - v0[i]

    def joined(self, which: Iterable[int]) -> manifold3d.Manifold:
        """Some shells that keep clear of each other, facing outwards, as one solid for a union. Faces that lie in one
        plane but for the rounding of their corners are in one plane for the kernel."""
        which = list(which)
        off = min(4.0 * float(self.off[which].max()), 0.1 * float(self.contact[which].min()))
        return _precise(_join([self.part(i, 1, unite=True) for i in which]), off)

    def like(self, solid: manifold3d.Manifold, i: int) -> manifold3d.Manifold:
        """A solid whose faces look like shell i."""
        verts, _, labels, _, _ = self.part(i, 1, unite=True)
        at, tris, _, start, end = _arrays(solid.to_mesh64())
        at = np.column_stack([at[:, :3], np.tile(verts[0, 3:], (len(at), 1))])
        return _join([(at, tris, np.full(len(tris), labels[0]), start, end)])

    def differ(self, i: int, j: int, paint: Paint) -> bool:
        """Whether shell i has another material than shell j, or one colour that shell j has not."""
        if self._looks is None:
            self._looks = {}
        for k in (i, j):
            if k not in self._looks:
                verts, _, labels, _, _ = self.part(k, 1)
                colour = verts[:, list(paint.colour)]
                plain = float(np.ptp(colour, axis=0).max(initial=0.0)) < 0.01
                material = frozenset(np.unique(paint.material(labels)).tolist())
                self._looks[k] = material, colour.mean(axis=0) if plain else None
        (material, colour), (other, there) = self._looks[i], self._looks[j]
        if material != other or colour is None:
            return material != other
        return there is None or bool((np.abs(colour - there) > 0.01).any())

    def labelled(self, union: manifold3d.Manifold) -> _Arrays:
        """The arrays of a union of shells, its triangles labelled as those of the mesh that they come from."""
        verts, tris, own, start, end = _arrays(union.to_mesh64())
        labels = self._sorted[0][2][own.astype(np.int64) - 1] if self.painted else own
        return verts, tris, labels, start, end

    def solids(self, which: Iterable[int], first: int) -> manifold3d.Manifold:
        """Some shells, each as a solid, in one mesh; the face_id of a triangle is the number of its shell here, counted
        from `first`."""
        parts = []
        for k, i in enumerate(which, start=first):
            verts, tris, labels, *merge = self.part(i, 1)
            parts.append((verts[:, :3], tris, np.full(len(labels), k), *merge))
        return _join(parts)  # type: ignore[arg-type]

    def pairs(self) -> tuple[np.ndarray, np.ndarray]:
        """(the pairs (i, j) of shells with a volume, i < j, whose boxes touch, which of them overlap by more than a
        contact)."""
        ids = np.flatnonzero(~self.flat)
        if len(ids) < 2:
            return np.zeros((0, 2), dtype=np.int64), np.zeros(0, dtype=bool)
        lo, hi, off, contact = (x[ids] for x in (self.lo, self.hi, self.off, self.contact))
        axis = int(np.argmax(np.ptp(lo + hi, axis=0) / np.maximum((hi - lo).mean(axis=0), 1e-300)))
        order = np.argsort(lo[:, axis], kind="stable")
        ids, lo, hi, off, contact = (x[order] for x in (ids, lo, hi, off, contact))
        ends = np.searchsorted(lo[:, axis], hi[:, axis] + 4.0 * off.max(), side="right")
        count = np.maximum(ends - np.arange(len(ids)) - 1, 0)
        found, over, start, total = [], [], 0, np.cumsum(count)
        while start < len(ids):  # a few million pairs at a time
            end = max(int(np.searchsorted(total, (total[start - 1] if start else 0) + 4_000_000)), start + 1)
            here = count[start:end]
            of = np.repeat(np.arange(start, end), here)
            other = of + 1 + np.arange(len(of)) - np.repeat(np.cumsum(here) - here, here)
            deep = np.minimum(hi[of], hi[other]) - np.maximum(lo[of], lo[other])
            rough = off[of] + off[other]
            hit = (deep >= -2.0 * rough).all(axis=1)
            found.append(np.sort(np.column_stack([ids[of[hit]], ids[other[hit]]]), axis=1))
            over.append(((deep - rough).min(axis=1) > np.minimum(contact[of], contact[other]))[hit])
            start = end
        return np.vstack(found), np.concatenate(over)


def _begins(shell: np.ndarray, n: int) -> np.ndarray:
    """Where each shell begins in a list that is sorted by shell, and the end."""
    return np.concatenate([[0], np.cumsum(np.bincount(shell, minlength=n))])


def _thickness(volume: np.ndarray, area: np.ndarray) -> np.ndarray:
    """2 V / A of bodies: the thickness of a flat one."""
    return 2.0 * np.abs(volume) / np.maximum(area, 1e-300)


def _encloses_nothing(volume: np.ndarray, area: np.ndarray, seen: np.ndarray, off: np.ndarray) -> np.ndarray:
    """Which shells have no more volume than the rounding of their corners gives to a flat one (area, seen:
    _Solids.area)."""
    return (np.abs(volume) < 0.9 * (seen * off).sum(axis=1)) | (_thickness(volume, area) <= _NOTHING_MM)


# --- which shell lies in which ---------------------------------------------------------------------------------------


# how one shell lies in another one: not; without a skin all round that is thinner than a contact (the other one lies in
# it then); but for less than a contact; all of it
_OUT, _SKIN, _HAIR, _IN = range(4)


class _Nest:
    """How the shells lie to each other, by their numbers."""

    def __init__(self) -> None:
        self.holders: dict[int, set[int]] = {}  # shell -> those that hold all of it
        self.alike: list[tuple[int, int]] = []
        self.cross: dict[tuple[int, int], _Overlap] = {}  # by i < j
        self.hair: dict[tuple[int, int], _Overlap] = {}  # (i, j): i lies in j but for less than a contact
        self.skin: list[tuple[int, int]] = []  # (i, j): i holds j, but would lie in it without its skin
        self.unsure: set[int] = set()
        self.layer: dict[int, int] = {}  # shell -> its layer: those of one keep clear of each other

    def add(self, i: int, j: int, i_in_j: int, j_in_i: int, overlap: _Overlap) -> None:
        if i_in_j >= _HAIR and j_in_i >= _HAIR:
            self.alike.append((i, j))
        elif i_in_j >= _HAIR or j_in_i >= _HAIR:
            inner, outer, how, back = (i, j, i_in_j, j_in_i) if i_in_j >= _HAIR else (j, i, j_in_i, i_in_j)
            self.holders.setdefault(inner, set()).add(outer)
            if how == _HAIR:
                self.hair[inner, outer] = overlap
            if back == _SKIN:
                self.skin.append((outer, inner))
        else:
            self.cross[min(i, j), max(i, j)] = overlap


def _nest(sh: _Shells, ctx: Ctx | None) -> _Nest:
    """How all shells lie whose boxes overlap. They are sorted into layers of shells that keep clear of each other, and
    one boolean compares two whole layers: a body with its cavities, a scan with its crumbs, the rings of a chain.
    Shells that touch are in different layers: the boolean would join what they have in common with another one to one
    piece."""
    nest = _Nest()
    touching, over = sh.pairs()
    pairs = touching[over]
    count = np.bincount(pairs.reshape(-1), minlength=sh.n)
    beside: dict[int, list[int]] = {int(i): [] for i in np.flatnonzero(count)}
    for i, j in touching[(count[touching] > 0).all(axis=1)].tolist():
        beside[i].append(j)
        beside[j].append(i)
    layer = nest.layer
    for i in sorted(beside, key=lambda i: (-int(count[i]), i)):
        taken = {layer[j] for j in beside[i] if j in layer}
        layer[i] = next(k for k in range(len(taken) + 1) if k not in taken)
    between: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for i, j in pairs.tolist():
        a, b = (i, j) if layer[i] < layer[j] else (j, i)
        between.setdefault((layer[a], layer[b]), []).append((a, b))
    for i in np.flatnonzero(sh.tied).tolist():  # what is a room there nobody can tell, nor what lies in it
        near = (sh.lo <= sh.hi[i]).all(axis=1) & (sh.hi >= sh.lo[i]).all(axis=1) & ~sh.flat
        nest.unsure.update([i, *np.flatnonzero(near).tolist()])
    for _, found in sorted(between.items()):
        if ctx is not None:
            ctx.check_cancel()
        _compare(sh, nest, found)
    return nest


def _compare(sh: _Shells, nest: _Nest, pairs: list[tuple[int, int]]) -> None:
    """The shells of two layers: the pairs (one of the first, one of the second) whose boxes overlap."""
    first, second = (sorted({pair[k] for pair in pairs}) for k in (0, 1))
    near: dict[int, list[int]] = {}
    for i, j in pairs:
        near.setdefault(i, []).append(j)
        near.setdefault(j, []).append(i)
    try:
        shared = sh.solids(first, 1) ^ sh.solids(second, 1 + len(first))
        if shared.is_empty():
            return
        volume = float(shared.volume())
        for side in (first, second):
            whole = float(np.abs(sh.volume[side]).sum())
            if len(side) == len(pairs) and abs(volume - whole) <= 1e-9 * whole:  # each lies in its only neighbour
                for i in side:
                    j = near[i][0]
                    nest.add(i, j, _IN, _within(sh, j, i, abs(float(sh.volume[i]))), (0.0, _place(sh.centre[i])))
                return
        for (i, j), overlap in _overlaps(sh, shared, first, second, near).items():
            nest.add(i, j, _within(sh, i, j, overlap[0]), _within(sh, j, i, overlap[0]), overlap)
    except manifold3d.ManifoldError:
        if len(pairs) > 1:
            for pair in pairs:
                _compare(sh, nest, [pair])
        else:
            nest.unsure.update(pairs[0])


def _within(sh: _Shells, i: int, j: int, overlap: float) -> int:
    """Whether shell i lies in shell j, given the volume that they share: _IN, _HAIR, _SKIN or _OUT."""
    volume = abs(float(sh.volume[i]))
    left, off = volume - overlap, np.maximum(sh.off[i], sh.off[j])
    if left <= 1e-9 * volume:
        return _IN
    if left > min(sh.contact[i], sh.contact[j]) * sh.area[i] + 2.0 * float(sh.seen[i] @ off):
        return _OUT
    rest = sh.solids([i], 1) - sh.solids([j], 1)
    if rest.is_empty():
        return _IN
    mesh = rest.to_mesh64()
    found = _measured(mesh)
    if _counts(sh, i, j, found).any():
        return _SKIN if (found.volume < 0).any() and not _counts(sh, i, j, _with_cavities(mesh, found)).any() else _OUT
    return _HAIR if (found.volume > 2.0 * found.seen.sum(axis=1) * sh.least).any() else _IN


class _Pieces(NamedTuple):
    """The shells of a boolean result."""

    volume: np.ndarray  # signed
    area: np.ndarray
    thick: np.ndarray
    centre: np.ndarray
    seen: np.ndarray  # as _Solids.area gives it
    of: np.ndarray  # the shell of each triangle


def _measured(mesh: Any) -> _Pieces:
    verts = np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3]
    tris = _canonical_merge(mesh)[np.asarray(mesh.tri_verts, dtype=np.int64)]
    n, shell = _connected(tris, len(verts))
    solids = _Solids(verts, tris, shell, n)
    area, seen = solids.area()
    return _Pieces(solids.volume, area, _thickness(solids.volume, area), solids.centre(), seen, shell)


def _with_cavities(mesh: Any, found: _Pieces) -> _Pieces:
    """The same with every cavity as a part of the smallest piece round it: a skin all round a body is thin, while its
    outer and its inner side each look as thick as the body."""
    corners = np.asarray(mesh.vert_properties, dtype=np.float64)[np.asarray(mesh.tri_verts, dtype=np.int64), :3]
    lo, hi = np.full((len(found.volume), 3), np.inf), np.full((len(found.volume), 3), -np.inf)
    np.minimum.at(lo, found.of, corners.min(axis=1))
    np.maximum.at(hi, found.of, corners.max(axis=1))
    volume, area = found.volume.copy(), found.area.copy()
    outer, inner = np.flatnonzero(found.volume > 0), np.flatnonzero(found.volume < 0)
    for i in inner.tolist():
        around = outer[((lo[outer] <= lo[i]) & (hi[outer] >= hi[i])).all(axis=1)]
        if len(around):
            home = around[np.argmin(found.volume[around])]
            volume[home] += volume[i]
            area[home] += area[i]
            volume[i] = 0.0
    return found._replace(volume=volume, area=area, thick=_thickness(volume, area))


def _counts(sh: _Shells, i: int, j: int, found: _Pieces, which: Any = slice(None)) -> np.ndarray:
    """Which pieces of what the shells i and j share, or do not share, are more than a contact and than their rounding.
    Both faces of a contact may be off by the tolerance of their tessellation, so a few spots of it may be twice as
    thick."""
    off = np.maximum(sh.off[i], sh.off[j])
    volume, contact = np.abs(found.volume[which]), min(sh.contact[i], sh.contact[j])
    few = volume.sum() < 0.1 * contact * min(sh.area[i], sh.area[j])
    return (found.thick[which] > (2.0 * contact if few else contact)) & (volume > 2.0 * found.seen[which] @ off)


def _overlaps(
    sh: _Shells, shared: manifold3d.Manifold, first: list[int], second: list[int], near: dict[int, list[int]]
) -> dict[tuple[int, int], _Overlap]:
    """(volume, middle of the largest piece) of what two shells share, for those that share more than a contact. A piece
    is of the two shells that its triangles come from. One with triangles of a single shell is all of that shell, and
    lies in the only one of the other layer that is near it: those of a layer keep clear of each other."""
    mesh = shared.to_mesh64()
    seen = _measured(mesh)
    marks, n = _face_ids(mesh).astype(np.int64), len(seen.volume)
    low, high = np.full(n, len(first) + len(second) + 1), np.zeros(n, dtype=np.int64)
    np.minimum.at(low, seen.of, marks)
    np.maximum.at(high, seen.of, marks)
    found: dict[tuple[int, int], list[int]] = {}
    for piece, (a, b) in enumerate(zip(low.tolist(), high.tolist())):
        if a <= len(first) < b:
            pair = first[a - 1], second[b - 1 - len(first)]
        else:
            i = first[a - 1] if b <= len(first) else second[a - 1 - len(first)]
            j = near[i][0]
            pair = (i, j) if b <= len(first) else (j, i)
        found.setdefault(pair, []).append(piece)
    out = {}
    for (i, j), pieces in found.items():
        if _counts(sh, i, j, seen, pieces).any():
            most = max(pieces, key=lambda p: seen.volume[p])
            out[i, j] = (float(seen.volume[pieces].sum()), _place(seen.centre[most]))
    return out


def _place(p: np.ndarray) -> Vec3:
    x, y, z = (float(c) + 0.0 for c in p)
    return (x, y, z)


# --- the rule --------------------------------------------------------------------------------------------------------


def judge(m: manifold3d.Manifold, *, ctx: Ctx | None = None, paint: Paint | None = None) -> Bodies:
    """The bodies of a closed mesh by the rule of the module docstring. A mesh with nothing wrong stays as it is. paint:
    how to tell an inlay from a body that adds nothing."""
    total = float(m.volume())
    mesh = m.to_mesh64()
    sh = _Shells(mesh)
    if sh.n == 1:
        if _is_flat(m, mesh):
            middle = np.reshape(m.bounding_box(), (2, 3)).mean(axis=0)
            return Bodies(m, total, (Fault("flat", (abs(total),), _place(middle), m.num_tri()),), empty=True, pieces=0)
        return Bodies(m, total) if total > 0 else _turn_all(m, mesh)
    rule = _Rule(sh, _nest(sh, ctx), paint)
    rule.apply()
    of = tuple(i if i in rule.gone else rule.body(i) for i in range(sh.n))
    turned = np.zeros(len(mesh.tri_verts), dtype=bool)
    for i in rule.turned:
        turned[sh.rows(i)] = True
    solid, pieces, cavities = rule.solid(m)
    return Bodies(solid, total, tuple(rule.faults), solid is not m, bool(sh.flat.all()), turned, pieces, cavities, of)


def judge_model(model: MeshModel, *, ctx: Ctx | None = None) -> Bodies:
    """What `judge` says about a mesh with its materials and colours."""
    materials = model.names.materials()

    def material(labels: np.ndarray) -> np.ndarray:
        found, at = np.unique(labels, return_inverse=True)
        return np.array([materials.get(int(x), -1) for x in found], dtype=np.int64)[at.reshape(-1)]

    colour = [3 + k for k, name in enumerate(model.props) if name in PROP_GROUPS["color"]]
    return judge(model.manifold, ctx=ctx, paint=Paint(material, colour))


def each(m: manifold3d.Manifold, found: Bodies) -> list[manifold3d.Manifold]:
    """The bodies of the mesh that `judge` was asked about, each with its own cavities, as they are."""
    if len(found.body_of) == 1:
        return [m]
    sh = _Shells(m.to_mesh64())
    bodies: dict[int, list[int]] = {}
    for i, body in enumerate(found.body_of):
        bodies.setdefault(body, []).append(i)
    return [_join([sh.part(i, 0) for i in own]) for _, own in sorted(bodies.items())]


def judge_arrays(verts: np.ndarray, tris: np.ndarray, *, ctx: Ctx | None = None) -> tuple[Bodies, np.ndarray]:
    """(what `judge` says about these triangles, which of them it turned round); E_MODEL_INVALID unless they are
    closed."""
    used, tri = np.unique(tris, return_inverse=True)
    m = _build(verts[used], tri.reshape(-1, 3), np.arange(1, len(tris) + 1), what="body")
    if m.is_empty():  # triangles that lie on each other
        raise CadError("E_MODEL_INVALID", "the body encloses nothing", INVALID_FIX)
    found = judge(m, ctx=ctx)
    turned = np.zeros(len(tris), dtype=bool)
    if found.turned is not None:
        turned[_face_ids(m.to_mesh64()).astype(np.int64)[found.turned] - 1] = True
    return found, turned


def edge_table(t: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Per half-edge (3m): undirected edge id, forward flag (lower vertex first), owner triangle; and use counts."""
    m = len(t)
    he = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    owner = np.tile(np.arange(m), 3)
    key = np.sort(he, axis=1)
    _, inv, counts = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    return inv.reshape(-1), he[:, 0] < he[:, 1], owner, counts


def orient(t: np.ndarray, weight: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, bool]:
    """(consistently oriented triangles, mask of flipped triangles, every manifold piece orientable). Of the two ways to
    orient a piece the one that flips less is taken, counted by `weight` (the area of each triangle; default: 1)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import breadth_first_order, connected_components

    t = np.asarray(t, dtype=np.int64).copy()
    m = len(t)
    if m == 0:
        return t, np.zeros(0, dtype=bool), True
    eid, fwd, owner, counts = edge_table(t)
    order = np.argsort(eid, kind="stable")
    es, os_, fs = eid[order], owner[order], fwd[order]
    pair = np.flatnonzero((es[1:] == es[:-1]) & (counts[es[:-1]] == 2))
    a, b = os_[pair], os_[pair + 1]
    rel = (fs[pair] == fs[pair + 1]).astype(np.int64)  # same direction on both sides: one of them must flip
    n_comp, comp = connected_components(coo_matrix((np.ones(len(a)), (a, b)), shape=(m, m)), directed=False)
    # one search for all pieces, from a node m that leads to the first triangle of each
    first = np.unique(comp, return_index=True)[1]
    rows, cols = np.r_[a, b, np.full(n_comp, m)], np.r_[b, a, first]
    links = coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(m + 1, m + 1)).tocsr()
    pred = breadth_first_order(links, m, return_predecessors=True)[1][:m].astype(np.int64)
    pred[first] = -1
    idx = np.flatnonzero(pred >= 0)
    step = np.zeros(m, dtype=np.int64)
    pairs, at = np.unique(np.minimum(a, b) * m + np.maximum(a, b), return_index=True)
    step[idx] = rel[at[np.searchsorted(pairs, np.minimum(pred[idx], idx) * m + np.maximum(pred[idx], idx))]]
    # parity to the root by pointer jumping: flip[i] = sum of rel along the tree path
    acc = step.copy()
    up = pred.copy()
    while (up >= 0).any():
        live = up >= 0
        acc[live] += acc[up[live]]
        nxt = np.full(m, -1, dtype=np.int64)
        nxt[live] = up[up[live]]
        up = nxt
    weight = np.ones(m) if weight is None else np.asarray(weight, dtype=np.float64)
    turned = np.bincount(comp, weights=weight * (acc % 2), minlength=n_comp)
    more = turned > 0.5 * np.bincount(comp, weights=weight, minlength=n_comp) * (1 + 1e-9)
    flip = (acc + more[comp]) % 2
    t[flip == 1] = t[flip == 1][:, ::-1]
    # check: every shared edge used once in each direction
    eid2, fwd2, _, counts2 = edge_table(t)
    shared = counts2[eid2] == 2
    fwd_count = np.bincount(eid2[shared], weights=fwd2[shared].astype(float), minlength=len(counts2))
    ok = bool(np.all(fwd_count[counts2 == 2] == 1))
    return t, flip == 1, ok


def put_right(model: MeshModel, found: Bodies, *, name: str, ctx: Ctx | None = None) -> MeshModel:
    """The model with the valid solid that `judge` found for it; the model itself when nothing had to change. Faces keep
    their names; those that a union swallowed are gone, with W_ATTRIBUTES_LOST when no other one has their material."""
    if not found.changed:
        return model
    out = model._derived(found.solid, provenance=model.provenance)
    left = set(out.names.materials().values())
    lost = [m.name for k, m in enumerate(model.materials) if k in model.names.materials().values() and k not in left]
    if lost:
        msg = f"{name}: no face with the material {', '.join(lost)} is left, its body is there twice or lies in others"
        guards.warn("W_ATTRIBUTES_LOST", msg, ctx=ctx, lost=lost)
    return out


def _is_flat(m: manifold3d.Manifold, mesh: Any) -> bool:
    """Whether a mesh of one shell encloses nothing."""
    volume, area, reach = abs(m.volume()), m.surface_area(), float(np.abs(m.bounding_box()).max())
    if volume > 1.1e-7 * reach * area and 2.0 * volume > _NOTHING_MM * area:  # more than the last digit of any file
        return False
    verts, tris, *_ = _arrays(mesh)
    _, seen = _Solids(verts, tris, np.zeros(len(tris), dtype=np.int64), 1).area()
    off = rounding(verts[:, :3], np.abs(verts[:, :3]).max(axis=0)[None])
    return bool(_encloses_nothing(np.array([volume]), np.array([area]), seen, off)[0])


def _turn_all(m: manifold3d.Manifold, mesh: Any) -> Bodies:
    """A mesh of one shell that is inside out."""
    verts, tris, labels, *merge = _arrays(mesh)
    centre = _Solids(verts, tris, np.zeros(len(tris), dtype=np.int64), 1).centre()[0]
    fault = Fault("inside_out", (-float(m.volume()),), _place(centre), len(tris))
    solid = _join([(verts, tris[:, ::-1], labels, *merge)])  # type: ignore[arg-type]
    return Bodies(solid, float(m.volume()), (fault,), changed=True, turned=np.ones(len(tris), dtype=bool))


def _arrays(mesh: Any) -> _Arrays:
    start, end = (np.asarray(x, dtype=np.int64) for x in (mesh.merge_from_vert, mesh.merge_to_vert))
    verts, tris = np.asarray(mesh.vert_properties, dtype=np.float64), np.asarray(mesh.tri_verts, dtype=np.int64)
    return verts, tris, _face_ids(mesh), start, end


def _copies(nest: _Nest, sense: np.ndarray) -> tuple[set[int], list[tuple[int, int]]]:
    """(the shells that are there already, those that are there once facing outwards and once inwards), of each set of
    equal shells."""
    sets: list[set[int]] = []
    for pair in nest.alike:
        met = [s for s in sets if s.intersection(pair)]
        sets = [s for s in sets if s not in met] + [set(pair).union(*met)]
    gone, twins = set(), []
    for equal in sets:
        out, inwards = (sorted(i for i in equal if sense[i] == way) for way in (1, -1))
        gone.update(out[1:], inwards[1:])
        if out and inwards:
            twins.append((out[0], inwards[0]))
    return gone, twins


def _turned(sh: _Shells, holders: dict[int, set[int]], sense: np.ndarray, inward: Sequence[int]) -> set[int]:
    """The shells to turn round: `inward`, the outermost ones that face inwards. One takes along what it holds when each
    shell in it is the wrong way round too, counted from the outside: out, in, out, ..."""
    nests: dict[int, list[int]] = {i: [] for i in inward}
    for i, held in holders.items():
        if held:
            root = min((j for j in held if not holders.get(j)), key=lambda j: abs(sh.volume[j]), default=None)
            if root in nests:
                nests[root].append(i)
    out: set[int] = set()
    for root, inner in nests.items():
        depth = {i: len(holders[i].intersection([root, *inner])) for i in inner}
        whole = all(sense[i] == (-1 if depth[i] % 2 == 0 else 1) for i in inner)
        out.update([root, *inner] if whole else [root])
    return out


class _Rule:
    """The rule of the module docstring for the shells of a mesh, by their numbers."""

    def __init__(self, sh: _Shells, nest: _Nest, paint: Paint | None) -> None:
        self.sh, self.nest, self.paint = sh, nest, paint
        # +1: the shell faces outwards, -1: inwards, 0: it encloses nothing
        self.sense = np.where(sh.flat, 0, np.sign(sh.volume)).astype(np.int64)
        self.unsure = nest.unsure | set(np.flatnonzero(sh.flat).tolist())
        self.gone, twins = _copies(nest, self.sense)
        self.gone.update(room for _, room in twins if not nest.holders.get(room))  # a body and its copy inside out
        self.twins = [(i, room) for i, room in twins if room not in self.gone]
        self.holders = {i: held - self.gone for i, held in nest.holders.items() if i not in self.gone}
        self.faults: list[Fault] = []
        self.turned: set[int] = set()
        self.stays = self.unsure - self.gone
        # what became of others, by the first shell of each group: a solid, and whether it is one of material
        self.made: dict[int, tuple[manifold3d.Manifold, bool]] = {}
        self.first: dict[int, int] = {}  # shell -> the first of its group, when it is part of the material
        self.level: dict[int, tuple[int, int, int]] = {}  # shell -> its group, how deep that lies, the bodies around it
        self.inlays: dict[int, list[int]] = {}  # the first shell of a body -> those of its inlays

    def fault(self, kind: Kind, *which: int, most: _Overlap | None = None) -> None:
        sh = self.sh
        volumes = tuple(float(abs(sh.volume[i])) for i in which)
        common, place = most or (None, _place(sh.centre[which[0]]))
        self.faults.append(Fault(kind, volumes, place, sum(len(sh.rows(i)) for i in which), common))

    def around(self, group: Iterable[int]) -> set[int]:
        """The shells that hold a group."""
        return set().union(*(self.holders.get(i, ()) for i in group)).difference(group)

    def body(self, i: int) -> int:
        """The body that a shell belongs to: a cavity to the smallest one that holds it."""
        held = [j for j in self.holders.get(i, ()) if self.sense[j] > 0] if self.sense[i] < 0 else []
        return min(held, key=lambda j: (abs(self.sh.volume[j]), j), default=i)

    def apply(self) -> None:
        outermost = [i for i in np.flatnonzero(self.sense < 0).tolist() if not self.holders.get(i)]
        equal = {i for pair in self.twins for i in pair}  # these are the same two the other way round
        self.turned = _turned(
            self.sh,
            {i: held - equal for i, held in self.holders.items() if i not in equal},
            self.sense,
            [i for i in outermost if i not in self.gone and i not in self.unsure],
        )
        for i in self.turned:
            self.sense[i] = -self.sense[i]
        for i, room in self.twins:
            if self.sense[list(self.holders[room])].sum() > 0:  # a cavity and the body that fills it
                self.holders[i].add(room)
            else:
                self.gone.add(room)
                self.holders = {k: held - {room} for k, held in self.holders.items()}
        # the same with a body that is a hair larger; where both lie in no other material it is a body with a thin wall
        for i, room in self.nest.skin:
            others = self.holders.get(room, set()) - {i}
            fills = self.sense[i] > 0 > self.sense[room] and others <= self.holders.get(i, set())
            if fills and self.sense[list(others)].sum() > 0:
                self.holders[room] = others
                self.holders[i].add(room)
        for i in sorted(self.gone):
            self.fault("copy", i)
        for i in sorted(self.turned):
            if not self.holders.get(i):
                self.fault("inside_out", i)
        for group, pairs in self._groups([i for i in range(self.sh.n) if i not in self.gone]):
            bodies = [i for i in group if self.sense[i] > 0]
            rooms = [i for i in group if self.sense[i] < 0]
            n = self._bodies_around(group)
            if self.unsure.intersection(group):
                continue
            if n > 0 and not rooms:
                self._buried(bodies)
            elif n == 0 and not bodies:
                for i in rooms:
                    self.fault("void", i)
            elif pairs:
                self._cross(group, bodies, rooms, n, pairs)
            elif n < 2:  # else another body fills this cavity, and that one is named
                self.stays.add(group[0])
                self.first.update(dict.fromkeys(bodies, group[0]))
        for i in sorted(self.unsure):
            self.fault("flat" if self.sh.flat[i] and not self.sh.tied[i] else "unsure", i)

    def _bodies_around(self, group: list[int]) -> int:
        """The winding number around a group: that around the innermost group which holds it, and what those of that
        group add which do. Less than empty there is not: a cavity in no material counts for nothing."""
        held = self.around(group)
        inner = max((self.level[j][:2][::-1] for j in held), default=None)
        n = 0
        if inner is not None:
            own = [j for j in held if self.level[j][0] == inner[1]]
            n = max(0, self.level[own[0]][2] + int(sum(self.sense[j] for j in own)))
        self.level.update(dict.fromkeys(group, (group[0], len(held), n)))
        return n

    def _groups(self, which: Sequence[int]) -> list[tuple[list[int], list[_Crossing]]]:
        """The shells that cross each other, directly or by others, with the pairs that do; each other one alone. What
        lies outside comes first."""
        parent = {i: i for i in which}

        def root(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        # a cavity that sticks out of its body, by however little, crosses its surface
        hair = (x for x in self.nest.hair.items() if self.sense[x[0][0]] < 0 < self.sense[x[0][1]])
        judged = set(which) - self.unsure
        crossing = [x for x in (*self.nest.cross.items(), *hair) if x[0][0] in judged and x[0][1] in judged]
        for (i, j), _ in crossing:
            parent[root(j)] = root(i)
        while True:
            groups: dict[int, list[int]] = {}
            for i in parent:
                groups.setdefault(root(i), []).append(i)
            # what holds one of them holds them all; where contacts blur that, it is one of them
            more = [
                (i, j)
                for group in groups.values()
                if len(group) > 1
                for j in self.around(group).intersection(parent)
                for i in group
                if j not in self.holders.get(i, ())
            ]
            if not more:
                break
            for i, j in more:
                parent[root(j)] = root(i)
        pairs: dict[int, list[_Crossing]] = {}
        for one in crossing:
            pairs.setdefault(root(one[0][0]), []).append(one)
        found = [(group, pairs.get(first, [])) for first, group in groups.items()]
        return sorted(found, key=lambda x: (len(self.around(x[0])), x[0]))

    def _buried(self, bodies: list[int]) -> None:
        """Bodies in the material of others: they add nothing, but for inlays."""
        inlaid = []
        around = [j for j in self.around(bodies) if j in self.first]
        if self.paint is not None and around:
            home = min(around, key=lambda j: (abs(self.sh.volume[j]), j))
            inlaid = [i for i in bodies if self.sh.differ(i, home, self.paint)]
        for i in bodies:
            self.fault("inlay" if i in inlaid else "buried", i)
        if inlaid:
            self.inlays.setdefault(self.first[home], []).append(inlaid[0])
            self.first.update(dict.fromkeys(inlaid, inlaid[0]))
            self.made[inlaid[0]] = _union([self.sh.joined([i]) for i in inlaid]), True

    def _cross(self, group: list[int], bodies: list[int], rooms: list[int], n: int, pairs: list[_Crossing]) -> None:
        """Shells that cross, with n bodies around them."""
        solid = self._boundary(bodies, rooms, n, pairs)
        if solid is None:
            self.stays.update(group)
        else:
            self.made[group[0]] = solid, n == 0
        if n == 0:
            self.first.update(dict.fromkeys(bodies, group[0]))
        own = sorted({self.body(i) for i in group})
        kind: Kind = "overlap" if len(own) > 1 else "open" if bodies else "cavities"
        # rooms of bodies that overlap need no words of their own: the bodies are named
        if kind != "cavities" or n < 2 or solid is None:
            most = max(overlap for _, overlap in pairs)
            self.fault("unsure" if solid is None else kind, *(own if kind == "overlap" else rooms), most=most)

    def _boundary(
        self, bodies: list[int], rooms: list[int], n: int, pairs: list[_Crossing]
    ) -> manifold3d.Manifold | None:
        """The material of bodies and rooms that cross, or, when n bodies lie around them, what they leave empty in
        there; None when the kernel gives no sensible answer. A point is empty when it lies in no fewer rooms than
        bodies: in k rooms at least, and in fewer than k + 1 - n of these bodies."""
        size = np.abs(self.sh.volume)
        try:
            solid = manifold3d.Manifold()
            if n == 0:
                solid = _union([self.sh.joined([i]) for i in bodies])
                # all of them less what each two share (others may touch) is the least that can come out
                own = set(bodies)
                shared = sum(volume for (i, j), (volume, _) in pairs if i in own and j in own)
                shared += sum(size[i] * len(own.intersection(self.holders.get(i, ()))) for i in bodies)
                shared += float(self.sh.contact[bodies] @ self.sh.area[bodies])
                least = max(size[bodies].sum() - shared, size[bodies].max()) * (1 - 1e-6)
                if not least <= solid.volume() <= size[bodies].sum() * (1 + 1e-6):
                    return None
            if not rooms:
                return solid
            inwards = set(rooms)
            met = {i for pair, _ in pairs if inwards.intersection(pair) for i in pair} | self.around(rooms)
            met.update(i for i in bodies if inwards.intersection(self.holders.get(i, ())))
            full, empty = self._levels([i for i in bodies if i in met]), self._levels(rooms)
            void = _union(
                [
                    empty[k - 1] - full[k - n] if k - n < len(full) else empty[k - 1]
                    for k in range(max(n, 1), len(empty) + 1)
                ]
            )
            void, _ = self._things(void)
            if not 0 <= void.volume() <= size[rooms].sum() * (1 + 1e-6):
                return None
            return solid - void if n == 0 else void
        except manifold3d.ManifoldError:
            return None

    def _things(self, solid: manifold3d.Manifold) -> tuple[manifold3d.Manifold, np.ndarray]:
        """(the solid that a boolean made without its crumbs; how many shells of it face outwards and inwards)."""
        solid, volumes, _ = without_crumbs(solid, self.sh.off.max(axis=0))
        return solid, np.array([(volumes > 0).sum(), (volumes < 0).sum()])

    def _levels(self, which: Sequence[int]) -> list[manifold3d.Manifold]:
        """What lies in at least one of these shells, in at least two, ..."""
        layers: dict[int, list[int]] = {}
        for i in which:
            layers.setdefault(self.nest.layer.get(i, 0), []).append(i)
        out: list[manifold3d.Manifold] = []
        for _, clear in sorted(layers.items()):
            more = self.sh.joined(clear)
            for k, solid in enumerate(out):
                out[k], more = solid + more, solid ^ more
                if more.is_empty():
                    break
            else:
                out.append(more)
        return out

    def solid(self, m: manifold3d.Manifold) -> tuple[manifold3d.Manifold, int, int]:
        """(the valid solid, m itself when that is one; its pieces of material; its cavities)."""
        sh, sense = self.sh, self.sense
        if len(self.stays) == sh.n and not self.turned:
            return m, int((sense > 0).sum()), int((sense < 0).sum())
        for body, inner in self.inlays.items():
            whole = self.made[body][0] if body in self.made else sh.joined([body])
            self.made[body] = _cut(whole, [sh.like(self.made[i][0], body) for i in inner]), True
            self.stays.discard(body)
        parts = [sh.part(i, int(sense[i])) for i in sorted(self.stays)]
        count = np.array([sum(sense[i] == way for i in self.stays) for way in (1, -1)])
        for _, (made, material) in sorted(self.made.items(), key=lambda item: item[0]):
            solid, ways = self._things(made)
            if not solid.is_empty():
                verts, tris, *rest = sh.labelled(solid)
                parts.append((verts, tris if material else tris[:, ::-1], *rest))  # type: ignore[arg-type]
                count += ways if material else ways[::-1]
        return _join(parts), int(count[0]), int(count[1])


def without_crumbs(solid: manifold3d.Manifold, off: np.ndarray) -> tuple[manifold3d.Manifold, np.ndarray, np.ndarray]:
    """(the solid that a boolean made without the crumbs that it leaves where faces lie on each other, closed shells that
    enclose nothing; the volumes of the shells that stay, below zero for a cavity; those of the crumbs). off: what the
    corners of the operands may be off along x, y and z (weld.rounding)."""
    if solid.is_empty():
        return solid, np.zeros(0), np.zeros(0)
    mesh = solid.to_mesh64()
    found = _measured(mesh)
    thing = (np.abs(found.volume) > 2.0 * found.seen @ off) & (found.thick > _NOTHING_MM)
    if not thing.all():
        verts, tris, labels, *merge = _arrays(mesh)
        rows = thing[found.of]
        some = _join([(verts, tris[rows], labels[rows], *merge)]) if rows.any() else manifold3d.Manifold()  # type: ignore[arg-type]
        solid = some.with_precision(solid.get_precision())
    return solid, found.volume[thing], found.volume[~thing]


def _union(solids: Sequence[manifold3d.Manifold]) -> manifold3d.Manifold:
    return manifold3d.Manifold.batch_boolean(list(solids), manifold3d.OpType.Add)


def _cut(whole: manifold3d.Manifold, inlays: list[manifold3d.Manifold]) -> manifold3d.Manifold:
    """A body without its inlays. One that ends in the same face as the body, but for the last digits of a file, leaves
    no skin of that thickness over its place."""
    lo, hi = np.reshape(whole.bounding_box(), (2, 3))
    skin = 0.1 * min(CONTACT_MM, 1e-3 * float(np.linalg.norm(hi - lo)))
    return manifold3d.Manifold.batch_boolean([_precise(s, skin) for s in (whole, *inlays)], manifold3d.OpType.Subtract)


def _precise(solid: manifold3d.Manifold, mm: float) -> manifold3d.Manifold:
    """A solid whose faces the kernel takes to be in one plane when they are this near to it."""
    return solid.with_precision(max(KERNEL, mm / max(float(np.abs(solid.bounding_box()).max()), 1e-300)))


def _join(parts: Sequence[_Arrays]) -> manifold3d.Manifold:
    """One mesh of several that are not connected, exactly as they are."""
    first = np.cumsum([0, *(len(p[0]) for p in parts)])
    shift = [np.concatenate([p[k] + n for p, n in zip(parts, first)]) for k in (1, 3, 4)]
    return _build(np.vstack([p[0] for p in parts]), shift[0], np.concatenate([p[2] for p in parts]), *shift[1:])


# --- what to say about it --------------------------------------------------------------------------------------------

# kind -> (one body, several bodies, what became of it in a solid)
_WORDS: dict[Kind, tuple[str, str, str]] = {
    "inside_out": ("1 body is inside out", "{} bodies are inside out", "turned round"),
    "copy": ("1 body is there twice", "{} bodies are copies of others", "counted once"),
    "overlap": ("{} bodies overlap", "{} bodies overlap", "united"),
    "buried": (
        "1 body lies in the material of another one",
        "{} bodies lie in the material of others",
        "adding nothing (a cavity has to face inwards)",
    ),
    "inlay": (
        "1 body of another colour lies in the material of another one",
        "{} bodies of another colour lie in the material of others",
        "kept and cut out of the body around",
    ),
    "cavities": ("{} cavities overlap", "{} cavities overlap", "united"),
    "open": ("1 cavity breaks through the surface", "{} cavities break through the surface", "cut open"),
    "void": ("1 cavity lies in another cavity", "{} cavities lie in other cavities", "adding nothing"),
    "flat": ("1 body encloses nothing", "{} bodies enclose nothing", "left alone"),
    "unsure": ("1 body could not be judged", "{} bodies could not be judged", "left alone"),
}


def say(bodies: Bodies, *, solid: bool = True, turned: bool | None = None) -> str:
    """The faults in words, with the volume; solid=False: of a surface that stays as it is, but for the bodies that are
    inside out when turned=True."""
    parts = []
    for kind, (one, many, became) in _WORDS.items():
        found = [f for f in bodies.faults if f.kind == kind]
        if not found:
            continue
        n = sum(len(f.volumes_mm3) for f in found)
        places = [f"{' + '.join(f'{v:.6g}' for v in _some(f.volumes_mm3))} mm3 at {_at(f.at_mm)}" for f in _some(found)]
        more = [f"{len(found) - _QUOTED} more"] if len(found) > _QUOTED else []
        text = one.format(n) if n == 1 else many.format(n)
        done = solid if turned is None or kind != "inside_out" else turned
        parts.append(f"{text}{f', {became}' if done else ''}: {', '.join(places + more)}")
    volume, total = bodies.volume_mm3, bodies.sum_mm3
    share = f" ({(volume - total) / total * 100:+.3g} %)" if total > 1e-9 * volume else ""
    parts.append(f"{'volume' if solid else 'as a solid'} {volume:.6g} mm3, the plain sum is {total:.6g} mm3{share}")
    return "; ".join(parts)


def _some(items: Sequence[Any]) -> Sequence[Any]:
    return items[:_QUOTED]


def _at(p: Vec3) -> str:
    return "(" + ", ".join(f"{c:.4g}" for c in p) + ")"


def warn_faults(
    bodies: Bodies, name: str, *, ctx: Ctx | None = None, solid: bool = True, turned: bool | None = None
) -> None:
    """W_BODIES_FAULTY about a file or model `name`, when something is wrong with its bodies (solid, turned: as in
    say)."""
    if bodies.faults:
        kinds = list(dict.fromkeys(f.kind for f in bodies.faults))
        guards.warn("W_BODIES_FAULTY", f"{name}: {say(bodies, solid=solid, turned=turned)}", ctx=ctx, faults=kinds)
