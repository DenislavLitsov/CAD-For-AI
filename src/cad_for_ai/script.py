"""Helpers for code-as-CAD design scripts run by model.script (section 8.15).

A design script defines `build(**params)` (or another entry function) returning a shape or a dict of named parts:
build123d Shapes, CadQuery Shapes or Workplanes (anything whose `.wrapped` or `.val().wrapped` is a TopoDS_Shape),
manifold3d Manifolds, trimesh meshes or cad_for_ai models. These helpers declare its parameters and design intent:

    import build123d as bd
    from cad_for_ai.script import P, design, intent, tag

    @design(params={"wall_mm": P(1.6, "mm", ge=0.8), "gap_mm": P(0.35, "mm", ge=0.1)})
    def build(wall_mm: float, gap_mm: float) -> dict:
        base = bd.Box(60, 40, 20, align=bd.Align.MIN)
        tag(base.faces().sort_by(bd.Axis.Z)[-1], "rim")
        ...
        intent("clearance", ["lid", "base"], min_gap_mm=gap_mm, why="lid must drop in")
        return {"base": base, "lid": lid}

- `P(default, unit, ge, le, doc)`: a parameter: model.script converts unit strings ("2 mm", "0.1 in") to `unit` and
  checks the bounds (E_PARAM_RANGE); unknown params are E_PARAM_UNKNOWN.
- `tag(target, name)`: names B-rep faces or edges (a build123d Face, Edge, ShapeList or Shape), a manifold region made
  by `label`, or stores a selector string. Tagged B-rep faces are named "<part>.<name>" and the part gets the tag.
- `label(solid, name)`: stamps a manifold3d.Manifold with the feature label `name` (faces "<name>.top",
  "<name>.side[+x]", ... by normal, else "<name>.surface") before booleans, so the names survive them.
- `intent(kind, targets, why=, **params)`: an intent of a registered kind (section 4.10.1); targets are part names,
  tags or selectors relative to the result.
Outside model.script the helpers work too (a default recorder keeps what they record).
"""

from __future__ import annotations

import contextlib
import contextvars
import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

__all__ = ["P", "Recorder", "design", "intent", "label", "recording", "tag"]

F = TypeVar("F", bound=Callable[..., Any])
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass(frozen=True)
class P:
    """A design parameter: default value, unit symbol ("mm", "deg", ... or "" for plain numbers and other types),
    inclusive bounds and a one-line doc."""

    default: float | int | str | bool
    unit: str = ""
    ge: float | None = None
    le: float | None = None
    doc: str = ""


def design(*, params: Mapping[str, P] | None = None, intents: Sequence[Mapping[str, Any]] = ()) -> Callable[[F], F]:
    """Declare the parameters and the static intents of a build function (model.script reads them)."""
    for name, p in (params or {}).items():
        if not isinstance(p, P):
            raise TypeError(f"design(params=...): {name!r} must be a P(...) parameter")
        if not _NAME_RE.match(str(name)):
            raise ValueError(f"design(params=...): parameter name {name!r} must match [a-z][a-z0-9_]*")

    def deco(fn: F) -> F:
        fn.__cadforai_design__ = {"params": dict(params or {}), "intents": [dict(i) for i in intents]}  # type: ignore[attr-defined]
        return fn

    return deco


@dataclass
class Recorder:
    """What a running script recorded: tags (name, target), label id -> name, intents."""

    tags: list[tuple[str, Any]] = field(default_factory=list)
    labels: dict[int, str] = field(default_factory=dict)
    intents: list[dict[str, Any]] = field(default_factory=list)
    next_label: int = 1

    def new_label(self, name: str) -> int:
        """A label id unique within this recorder, named `name`."""
        label_id = self.next_label
        self.next_label += 1
        self.labels[label_id] = name
        return label_id


_DEFAULT = Recorder()
_ACTIVE: contextvars.ContextVar[Recorder | None] = contextvars.ContextVar("cadforai_script_recorder", default=None)


def _current() -> Recorder:
    rec = _ACTIVE.get()
    return rec if rec is not None else _DEFAULT


@contextlib.contextmanager
def recording() -> Iterator[Recorder]:
    """Record the tags, labels and intents of the code run inside the block (model.script uses it)."""
    rec = Recorder()
    token = _ACTIVE.set(rec)
    try:
        yield rec
    finally:
        _ACTIVE.reset(token)


def _check_name(name: str, what: str) -> None:
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise ValueError(f"{what} {name!r} must match [a-z][a-z0-9_]*")


def tag(target: Any, name: str) -> Any:
    """Tag faces or edges (build123d objects), a labelled manifold region, or a selector string; returns target."""
    _check_name(name, "tag name")
    if target is None:
        raise ValueError(f"tag {name!r}: nothing to tag (the target is None)")
    _current().tags.append((name, target))
    return target


def label(solid: Any, name: str) -> Any:
    """Stamp a manifold3d.Manifold with feature label `name` (roles by normal); returns the stamped Manifold."""
    _check_name(name, "label")
    import manifold3d
    import numpy as np

    from cad_for_ai.kernel.mesh import MeshModel

    if not isinstance(solid, manifold3d.Manifold):
        raise TypeError(f"label({name!r}) takes a manifold3d.Manifold, not {type(solid).__name__}")
    model = MeshModel.from_manifold(solid, feature=name, roles_by_normal=True)
    mesh = model.manifold.to_mesh64()
    labels = np.asarray(mesh.face_id).astype(np.int64)
    rec = _current()
    mapping: dict[int, int] = {}
    for old in sorted(int(x) for x in np.unique(labels)):
        text = model.names.name(old) if old else None
        mapping[old] = rec.new_label(str(text or f"{name}.surface"))
    new_ids = np.array([mapping[int(x)] for x in labels], dtype=np.uint64)
    kwargs: dict[str, Any] = {
        "vert_properties": np.ascontiguousarray(mesh.vert_properties, dtype=np.float64),
        "tri_verts": np.ascontiguousarray(mesh.tri_verts, dtype=np.uint64),
        "face_id": new_ids,
    }
    if len(mesh.merge_from_vert):
        kwargs["merge_from_vert"] = np.ascontiguousarray(mesh.merge_from_vert, dtype=np.uint64)
        kwargs["merge_to_vert"] = np.ascontiguousarray(mesh.merge_to_vert, dtype=np.uint64)
    return manifold3d.Manifold(manifold3d.Mesh64(**kwargs))


def intent(kind: str, targets: Sequence[str], *, why: str = "", **params: Any) -> None:
    """Record an intent of `kind` on `targets` (part names, tags or selectors) with unit-suffixed params."""
    if isinstance(targets, str):
        raise TypeError("intent(kind, targets): targets is a list of selectors, not one string")
    _current().intents.append(
        {"kind": str(kind), "targets": [str(t) for t in targets], "params": dict(params), "why": str(why)}
    )
