"""Identify the connected faces of an indexed hole while keeping neighbouring features separate."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.model import raw_ref

if TYPE_CHECKING:
    from cad_for_ai.kernel.brep import BrepModel

_ROLE = re.compile(r"(.+)\.(wall|floor|tip|cbore_wall|cbore_floor|csk)\[([0-9]+)\](?:~[0-9]+)?")
_TYPES = {"wall": "cyl", "floor": "plane", "tip": "cone", "cbore_wall": "cyl", "cbore_floor": "plane", "csk": "cone"}


def face_name(model: BrepModel, face: int) -> str:
    return model.names.name(face) or raw_ref(model, "face", face)


def removal_group(model: BrepModel, selection: Sequence[int], policy: str) -> tuple[list[int], list[int]]:
    """Return requested/expanded faces and their directly adjacent unselected faces."""
    adjacent = {}
    for i in range(len(model.edges())):
        faces = model.edge_faces(i)
        for f in faces:
            adjacent.setdefault(f, set()).update(g for g in faces if f != g)
    requested = set(selection)
    remove = set(requested)
    seen = set()
    if policy != "selected":
        for fid in selection:
            match = _ROLE.fullmatch(model.names.name(fid) or "")
            if not match or fid in seen:
                continue
            family, _, index = match.groups()
            todo = [fid]
            connected = set()
            has_wall = False
            while todo:
                node = todo.pop()
                if node in connected:
                    continue
                tag = _ROLE.fullmatch(model.names.name(node) or "")
                if not tag or tag[1] != family or tag[3] != index:
                    continue
                prop = model.face_props(node)
                if prop.type != _TYPES[tag[2]] or (prop.type == "cyl" and prop.convex is not False):
                    continue
                connected.add(node)
                has_wall |= tag[2] == "wall"
                todo.extend(adjacent.get(node, ()))
            seen.update(connected)
            if has_wall:
                remove.update(connected)
    missing = sorted(remove - requested)
    if missing and policy == "require_all":
        refs = [face_name(model, i) for i in missing]
        raise CadError(
            "E_PARAM_CONFLICT",
            f"The selection omits {len(missing)} connected hole face(s).",
            "Review the missing faces. Select all of them or use hole_policy=complete to fill the whole hole.",
            param="faces",
            candidates=[{"ref": ref} for ref in refs[:5]],
        )
    neighbours = {n for f in remove for n in adjacent.get(f, ())} - remove
    return list(dict.fromkeys([*selection, *missing])), sorted(neighbours)
