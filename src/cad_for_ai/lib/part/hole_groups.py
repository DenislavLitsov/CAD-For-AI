"""Identify connected hole faces while keeping neighbouring features separate."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.model import raw_ref

if TYPE_CHECKING:
    from cad_for_ai.kernel.brep import BrepModel

_ROLE = re.compile(r"(.+)\.(wall|floor|tip|cbore_wall|cbore_floor|csk)\[([0-9]+)\](?:~[0-9]+)?")
_TYPES = {"wall": "cyl", "floor": "plane", "tip": "cone", "cbore_wall": "cyl", "cbore_floor": "plane", "csk": "cone"}
_IMPORT_FACE = re.compile(r".+\.f[0-9]+(?:~[0-9]+)?")


def face_name(model: BrepModel, face: int) -> str:
    return model.names.name(face) or raw_ref(model, "face", face)


def _generic(model: BrepModel, face: int) -> bool:
    name = model.names.name(face)
    return not name or _IMPORT_FACE.fullmatch(name) is not None


def _imported_hole(model: BrepModel, seed: int, links: dict[int, list[tuple[int, int]]]) -> set[int]:
    """Follow a simple hole on a B-rep without feature labels.

    Only traverse full circles between concave coaxial cylinders, cones and
    their own planar disks or annuli. A shared top face is an opening, never
    an invitation to grow into a second hole or the outside of a sleeve.
    """
    import numpy as np

    def inner(i: int) -> bool:
        p = model.face_props(i)
        return p.type in {"cyl", "cone"} and p.convex is False

    def circle(e: int) -> bool:
        p = model.edge_props(e)
        return bool(
            p.type == "circle"
            and p.radius_mm
            and p.radius_mm > 0
            and math.isclose(p.length_mm, math.tau * p.radius_mm, rel_tol=1e-7, abs_tol=1e-9)
        )

    def floor(i: int) -> bool:
        edges = links.get(i, [])
        if not 1 <= len(edges) <= 2 or not _generic(model, i):
            return False
        if not all(inner(n) and circle(e) for n, e in edges):
            return False
        # A blind end has a single concave boundary. A counterbore
        # shoulder also has a convex boundary where the bore continues.
        signs = [model.edge_props(e).convex for _, e in edges]
        if signs.count(False) != 1 or signs.count(True) != len(edges) - 1:
            return False
        radii = [float(model.edge_props(e).radius_mm or 0) for _, e in edges]
        area = math.pi * (max(radii) ** 2 - (min(radii) ** 2 if len(radii) == 2 else 0))
        return math.isclose(model.face_props(i).area_mm2, area, rel_tol=1e-7, abs_tol=1e-9)

    first = seed
    if model.face_props(seed).type == "plane" and floor(seed):
        first = links[seed][0][0]
    if not inner(first):
        return set()
    initial = model.face_props(first)
    if initial.axis is None or initial.axis_point_mm is None:
        return set()
    axis = np.asarray(initial.axis)
    origin = np.asarray(initial.axis_point_mm)
    todo = [first]
    group: set[int] = set()
    openings = ends = cylinders = 0
    while todo:
        i = todo.pop()
        if i in group:
            continue
        prop = model.face_props(i)
        edges = links.get(i, [])
        if not _generic(model, i) or not 1 <= len(edges) <= 2 or not all(circle(e) for _, e in edges):
            return set()
        group.add(i)
        if prop.type == "plane":
            if not floor(i):
                return set()
            ends += int(len(edges) == 1)
            todo.extend(n for n, _ in edges)
            continue
        if not inner(i) or prop.axis is None or prop.axis_point_mm is None:
            return set()
        if (
            np.linalg.norm(np.cross(axis, prop.axis)) > 1e-7
            or np.linalg.norm(np.cross(axis, np.asarray(prop.axis_point_mm) - origin)) > 1e-6
        ):
            return set()
        if prop.type == "cyl":
            if len(edges) != 2:
                return set()
            cylinders += 1
        elif len(edges) == 1:
            ends += 1
        for n, e in edges:
            neighbour = model.face_props(n)
            if inner(n):
                todo.append(n)
            elif (
                neighbour.type == "plane"
                and neighbour.normal is not None
                and np.linalg.norm(np.cross(axis, neighbour.normal)) <= 1e-7
            ):
                if floor(n):
                    todo.append(n)
                elif model.edge_props(e).convex is True:
                    openings += 1
                else:
                    return set()
            else:
                return set()
    return group if seed in group and cylinders and openings and openings + ends == 2 else set()


def removal_group(model: BrepModel, selection: Sequence[int], policy: str) -> tuple[list[int], list[int], list[int]]:
    """Return requested/expanded faces and their directly adjacent unselected faces."""
    adjacent = {}
    links: dict[int, list[tuple[int, int]]] = {}
    for i in range(len(model.edges())):
        faces = model.edge_faces(i)
        for f in faces:
            adjacent.setdefault(f, set()).update(g for g in faces if f != g)
            links.setdefault(f, []).extend((g, i) for g in faces if f != g)
    requested = set(selection)
    remove = set(requested)
    seen = set()
    inferred: set[int] = set()
    if policy != "selected":
        for fid in selection:
            match = _ROLE.fullmatch(model.names.name(fid) or "")
            if fid in seen:
                continue
            if not match:
                if _generic(model, fid):
                    group = _imported_hole(model, fid, links)
                    if group:
                        seen.update(group)
                        inferred.update(group)
                        remove.update(group)
                    elif policy == "complete":
                        prop = model.face_props(fid)
                        if prop.type in ("cyl", "cone") and prop.convex is False:
                            raise CadError(
                                "E_PARAM_CONFLICT",
                                "The imported opening does not have a complete, unambiguous circular boundary.",
                                "Review the connected faces and select them explicitly with hole_policy=selected.",
                                param="faces",
                            )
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
    return list(dict.fromkeys([*selection, *missing])), sorted(neighbours), sorted(inferred)
