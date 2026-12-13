"""Face roles of the part.* and sheet.* ops (sections 2.6 and 8.4): the RoleFn callables BrepModel.from_shape and
BrepModel.derive call for faces that inherit no name, and the renaming of tool bodies (patterns, mirrors).

Roles per op:
- part.primitive: box top bottom side[+x|-x|+y|-y]; cylinder and cone top bottom wall; sphere and torus surface;
- part.extrude start end side[<sketch edge key>]; part.revolve face[<sketch edge key>] start end; part.sweep start end
  side[<sketch edge key>]; part.loft start end side[k] (k = edge index in the first profile);
- part.fillet blend[<edge name>] (corner patches blend[<vertex name>]); part.chamfer bevel[<edge name>];
  part.shell inner[<face name>]; part.offset blend[<edge or vertex name>] for the rounded joins;
- part.hole wall[i] floor[i] tip[i] cbore_wall[i] cbore_floor[i] csk[i] (i = index in at_mm);
- part.pattern: the tool face's role with the copy index appended to its key (<feature>.wall[2], <feature>.side[+x,2]);
- part.mirror: the mirror image of face N is <feature>.mirror[N]; part.split and the cut of a cutter: cut;
- sheet.base face; sheet.flange bend[<edge name>] flange[<edge name>]; sheet.hem hem[<edge name>].
Sketch edge keys are an entity's "key" (what sketch.* ops write, [a-z][a-z0-9_]*), else its "name" when that is a
word, else its id (e<k>), so a sketch.rect (keys n e s w) extrudes to side[n] ... side[w].

Faces with neither history nor a role keep the kernel defaults (<feature>.face[<source>], <feature>.face).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.names import Name

__all__ = [
    "ROLE_KEY_RE",
    "RoleTable",
    "constant",
    "copy_name",
    "entity_key",
    "from_generated",
    "primitive_roles",
    "renamed",
]

ROLE_KEY_RE = re.compile(r"[a-z][a-z0-9_]*")

RoleFn = Callable[[int, Any, Any], "tuple[str, str | None] | None"]


def entity_key(entity: Mapping[str, Any]) -> str:
    """The side key of a sketch entity: its "key" (written by the sketch.* ops), else its "name", when that is a word
    ([a-z][a-z0-9_]*); else its id."""
    for field in ("key", "name"):
        word = entity.get(field)
        if isinstance(word, str) and ROLE_KEY_RE.fullmatch(word):
            return word
    return str(entity.get("id", ""))


class RoleTable:
    """Roles of result faces known by their kernel shape: (TopoDS_Face, (role, key)) pairs found from an algorithm's
    history (generated faces, first and last shapes); a RoleFn looking faces up with IsSame.

    `fallback` answers faces the table does not hold (None: kernel default naming)."""

    def __init__(self, fallback: RoleFn | None = None) -> None:
        self._entries: list[tuple[Any, tuple[str, str | None]]] = []
        self._fallback = fallback

    def add(self, shape: Any, role: str, key: str | None = None) -> None:
        """Give `shape` (a face of the result, or a face the algorithm reports) the role (role, key)."""
        if not ROLE_KEY_RE.fullmatch(role):
            raise CadError("E_INTERNAL", f"bad role {role!r}", "report it: roles match [a-z][a-z0-9_]*")
        self._entries.append((shape, (role, key)))

    def add_all(self, shapes: Iterable[Any], role: str, key: str | None = None) -> None:
        """Give every shape in `shapes` the same role."""
        for s in shapes:
            self.add(s, role, key)

    def carry(self, algo: Any) -> None:
        """Give the images an algorithm reports for recorded shapes (`algo.Modified`) the same roles, so a cut that
        holes a cap keeps the cap's role."""
        for shape, role in list(self._entries):
            try:
                images = list(algo.Modified(shape))
            except Exception:  # noqa: BLE001 - OCP failures have no common base class
                images = []
            for img in images:
                self._entries.append((img, role))

    def lookup(self, face: Any) -> tuple[str, str | None] | None:
        """The role recorded for `face` (IsSame, so orientation does not matter), or None."""
        for shape, role in self._entries:
            try:
                if shape.IsSame(face):
                    return role
            except AttributeError:
                continue
        return None

    def __len__(self) -> int:
        return len(self._entries)

    def __call__(self, i: int, face: Any, origin: Any) -> tuple[str, str | None] | None:
        found = self.lookup(face)
        if found is not None:
            return found
        if self._fallback is not None:
            return self._fallback(i, face, origin)
        return None


def constant(role: str, key: str | None = None) -> RoleFn:
    """Every face that inherits nothing gets (role, key)."""

    def roles(i: int, face: Any, origin: Any) -> tuple[str, str | None]:
        return (role, key)

    return roles


def from_generated(role: str, kinds: Sequence[str] = ("edge", "vertex"), fallback: RoleFn | None = None) -> RoleFn:
    """Faces generated from a sub-shape of one of `kinds` get (role, <name of that sub-shape>): fillet blends,
    chamfer bevels, shell inner faces, offset joins."""

    def roles(i: int, face: Any, origin: Any) -> tuple[str, str | None] | None:
        if getattr(origin, "kind", None) == "generated" and origin.from_kind in kinds and origin.from_name:
            return (role, str(origin.from_name))
        if fallback is not None:
            return fallback(i, face, origin)
        return None

    return roles


def _props(face: Any, i: int) -> Any:
    from cad_for_ai.kernel.brep import _face_props

    return _face_props(face, i, None)


def primitive_roles(shape: str) -> RoleFn:
    """Roles of part.primitive: box top bottom side[+x|-x|+y|-y]; cylinder and cone top bottom wall; sphere and
    torus surface (by surface type and outward normal)."""

    def roles(i: int, face: Any, origin: Any) -> tuple[str, str | None]:
        p = _props(face, i)
        if p.type == "plane" and p.normal is not None:
            n = np.asarray(p.normal, dtype=float)
            k = int(np.argmax(np.abs(n)))
            if k == 2:
                return ("top", None) if n[2] > 0 else ("bottom", None)
            return ("side", ("+" if n[k] > 0 else "-") + "xyz"[k])
        if p.type in ("cyl", "cone"):
            return ("wall", None)
        return ("surface", None)

    return roles


def copy_name(name: str, feature: str, *, copy: int | None = None, role: str | None = None) -> str:
    """A tool face name moved to `feature`: pattern copies keep the role and append the copy index to the key
    (cyl.wall -> pat.wall[2], box.side[+x] -> pat.side[+x,2]); with `role` the whole old name becomes the key
    (mirror: hole.wall[0] -> mir.mirror[hole.wall[0]])."""
    parsed = Name.parse(name).base
    if role is not None:
        return str(Name(feature, role, str(parsed)))
    key = parsed.key
    if copy is not None:
        key = f"{key},{copy}" if key is not None else str(copy)
    return str(Name(feature, parsed.role, key))


def renamed(model: Any, rename: Callable[[str], str]) -> Any:
    """A copy of a BrepModel whose face names go through `rename` (unnamed faces stay unnamed); stored free-edge
    names are kept."""
    from cad_for_ai.kernel.names import NameTable

    table = NameTable()
    old = model.names
    for i, n in old.items():
        table.add(rename(n), [i])
    for n in old.edge_names():
        table.add_edge(n, old.edge_ids(n))
    return model.evolve(names=table)
