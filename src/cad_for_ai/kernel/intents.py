"""Built-in intent kinds (section 4.10.1), registered with register_intent_kind when this module is imported (the
cad_for_ai.kernel package imports it, so any kernel import registers them).

check.intent compiles them (WP-pipeline, lib/intent/compile.py; table in 8.15) into op calls: clearance ->
measure.clearance or asm.sweep over the joint; z_gap_layers -> check.fdm between=[a, b]; stop -> asm.sweep from home,
first_overlap_deg; solid_zone -> print.zones + gcode.coverage; no_seam -> gcode.seams; min_wall -> measure.thickness;
fit -> fit.check; symmetry -> measure.symmetry; load / fixture -> fe.voxel_static; max_mass -> measure.mass;
bed_face -> model.align then check.fdm; keep_out -> measure.clearance; dimension -> measure.distance or
measure.radius; envelope -> measure.bbox; min_radius -> measure.curvature; draft -> measure.draft; contact ->
measure.clearance; max_deflection -> fe.voxel_static; assert -> any op.

`params` maps each parameter to its unit symbol (unit-suffixed keys) or a type name: str, int, dict, list, dir
(a direction token or [x, y, z]), vec3 (three numbers), profile (a profile ref), plane (a plane spec).
Target counts: "0", "1", "2" or "1+" (one or more selectors).

An assert intent is the call of another op: what stands on the model is in its params.with, where `map_call` finds it.
Selectors there are relative to the model that has the intent. In an assembly, an assert that came with a part has the
target "<part>/all": it speaks of that part, in the part's own frame.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from types import MappingProxyType
from typing import Any, Literal, NamedTuple

from cad_for_ai.kernel.model import register_intent_kind

__all__ = ["BUILTIN_INTENT_KINDS", "BUILTIN_INTENT_SPECS", "map_call", "of_new_faces", "qualifiers"]

BUILTIN_INTENT_KINDS: tuple[str, ...] = (
    "clearance",
    "z_gap_layers",
    "stop",
    "solid_zone",
    "no_seam",
    "min_wall",
    "fit",
    "symmetry",
    "load",
    "fixture",
    "max_mass",
    "bed_face",
    "keep_out",
    "dimension",
    "envelope",
    "min_radius",
    "draft",
    "contact",
    "max_deflection",
    "assert",
)

# kind -> (targets, params, default near_policy, doc)
BUILTIN_INTENT_SPECS: Mapping[str, tuple[str, Mapping[str, str], str, str]] = MappingProxyType(
    {
        "clearance": (
            "2",
            {"min_gap_mm": "mm", "joint": "str", "range_deg": "deg"},
            "fail",
            "a and b keep at least min_gap_mm apart (over range_deg of joint when given)",
        ),
        "z_gap_layers": (
            "2",
            {"min_layers": "int", "printer": "profile"},
            "warn",
            "at least min_layers print layers of the printer it is made for stay empty between a and b",
        ),
        "stop": (
            "2",
            {"joint": "str", "at_deg": "deg", "tol_deg": "deg"},
            "fail",
            "a and b block each other when joint, turned from home, reaches at_deg (+- tol_deg), and not before",
        ),
        "solid_zone": (
            "1",
            {"direction": "dir", "reach_mm": "mm", "min_fill_ratio": "ratio", "min_along_ratio": "ratio"},
            "warn",
            "the region prints solid (fill >= min_fill_ratio, lines along direction >= min_along_ratio)",
        ),
        "no_seam": ("1+", {}, "warn", "no layer seam on these faces"),
        "min_wall": ("1", {"min_mm": "mm"}, "warn", "walls of the region are at least min_mm thick"),
        "fit": ("2", {"fit": "str"}, "warn", "hole and shaft form the ISO 286 fit (e.g. H7/g6)"),
        "symmetry": ("1", {"plane": "plane", "tol_mm": "mm"}, "warn", "the model is symmetric about plane within tol"),
        "load": (
            "1+",
            {"force_n": "n", "pressure_mpa": "mpa", "case": "str"},
            "warn",
            "a load case: force vector [x, y, z] or pressure on these faces",
        ),
        "fixture": ("1+", {"dofs": "str", "case": "str"}, "warn", "these faces are fixed in dofs (e.g. xyz)"),
        "max_mass": ("1", {"max_g": "g", "material": "profile"}, "warn", "the model weighs at most max_g"),
        "bed_face": ("1", {}, "warn", "this face lies on the print bed"),
        "keep_out": ("1", {"min_gap_mm": "mm"}, "fail", "other parts stay min_gap_mm away from the region"),
        "dimension": (
            "1+",
            {"nominal_mm": "mm", "plus_mm": "mm", "minus_mm": "mm", "dir": "int", "measure": "str"},
            "warn",
            "a toleranced distance between two targets or a diameter of one",
        ),
        "envelope": ("1", {"max_size_mm": "mm"}, "fail", "the bounding box fits within max_size_mm [x, y, z]"),
        "min_radius": ("1", {"min_mm": "mm"}, "warn", "concave radii of the region are at least min_mm"),
        "draft": ("1+", {"min_deg": "deg", "pull": "dir"}, "warn", "faces have at least min_deg draft along pull"),
        "contact": ("2", {"max_gap_mm": "mm"}, "warn", "a and b touch: gap <= max_gap_mm and no interference"),
        "max_deflection": (
            "1",
            {"max_mm": "mm", "case": "str"},
            "warn",
            "the region deflects at most max_mm under the load case",
        ),
        "assert": (
            "0",
            {"op": "str", "with": "dict", "assert": "list", "sev": "str"},
            "warn",
            "any op whose assertions must hold (generic requirement)",
        ),
    }
)


# Kinds that look at every face of a region and take the worst: a face more can only make them stricter.
_COVERING = ("clearance", "solid_zone", "no_seam", "min_wall", "keep_out", "min_radius", "draft", "max_deflection")
# Params of an op in an assert: those that list or check any number of faces, and those whose faces hold, load or heat
# the part.
_LOOKING = ("select", "region", "zones", "faces", "edges")
_ACTING = ("fixtures", "loads", "flux", "temps", "at")


def of_new_faces(kind: str, path: str = "") -> Literal["tell", "group", "join"]:
    """What an intent of this kind makes of faces that are added later and match a filter among its targets, or in an
    assert the selector at `path` (see map_call). "join": faces(type=cyl) is a rule there, and they belong to it.
    "tell": they would be another load, another support or another size, so the intent stays on its faces. "group": it can
    mean just the one face it picked, so they belong to it only when it picked several."""
    if kind != "assert":
        return "join" if kind in _COVERING else "tell"
    words = set(re.findall(r"[a-z_]+", path))
    return "tell" if words & {*_ACTING} else "join" if words & {*_LOOKING} else "group"


def qualifiers(model: Any) -> Collection[str]:
    """What can stand in front of a selector on `model`, with a slash: the parts of an assembly, the layers of a
    drawing."""
    if model.kind == "asm":
        return model.parts  # type: ignore[no-any-return]
    return model.layers if model.kind == "flat" else ()


def map_call(
    op: str, params: Mapping[str, Any], change: Callable[[str, str, Any], Any], fronts: Collection[str] = ()
) -> dict[str, Any]:
    """The params of a call of `op` with everything that stands on a model replaced by change(what, path, value). what:

    - "entity": a selector on the model that has the intent;
    - "text": any other string; in free-form values ({"at": "box.top", "force_n": [0, 0, -5]}) it can be a selector too;
    - "dir": a direction (a token or [x, y, z]); "word": one written as text ("-z" or "0,0,-1"); "force": [x, y, z] in N;
      "point": [x, y, z] in mm; "axes": the axes a support holds ("z" for a roller);
    - "other": a value that names a model ("lid::lid.top", or a whole model where a selector can stand);
    - "model": a param for a whole model (measure.deviation a, b); "(all)" stands for the model that has the intent.

    The op's signature tells them apart; an op that is not installed is read by the names of its keys. A call that names
    its model (or asm) speaks of that one: then only "other" and "model" are passed on. An op without such a param takes
    a bare word as a model and a path as a file. A selector that would be read as one gets brackets, "(bore)", and one
    with a part of the assembly or a layer in front ("lid/lid.top", "CUT/e1") is known by it (`fronts`, see
    qualifiers)."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.registry import active
    from cad_for_ai.core.schema import _typed_params

    try:
        nodes = {p.name: p.node for p in _typed_params(active().get(op))[0] or ()}
    except CadError:
        nodes = {}
    subject = "model" if not nodes or "model" in nodes else "asm" if "asm" in nodes else None
    found = [
        hit
        for key, value in params.items()
        if key != subject
        for hit in _on_a_model(nodes.get(key), (key,), value, None if subject else fronts)
    ]
    mine = params.get(subject) is None if subject else any(hit.what == "entity" for hit in found)
    out: dict[str, Any] = _with_lists(params)
    for path, what, value, kinds, is_key in sorted(found, key=lambda hit: hit.is_key):  # keys last: paths go by them
        if not mine and what not in ("other", "model"):
            continue
        place: Any = out
        for step in path[:-1]:
            place = place[step]
        label = "".join(f"[{step}]" if isinstance(step, int) else f".{step}" for step in path[: -1 if is_key else None])
        new = change(what, label[1:], value)
        if subject is None and what in ("entity", "other") and new != value and _reads_as_a_model(new, kinds):
            new = f"({new})"
        if is_key:
            items = [(new if key == path[-1] else key, item) for key, item in place.items()]
            place.clear()
            place.update(items)
        else:
            place[path[-1]] = new
    return out


def _with_lists(value: Any) -> Any:
    """A copy of nested values with lists for tuples."""
    if isinstance(value, Mapping):
        return {key: _with_lists(item) for key, item in value.items()}
    return [_with_lists(item) for item in value] if isinstance(value, (list, tuple)) else value


# Free-form values have no types: the names of their keys tell what a token or three numbers are.
_DIRECTIONS = ("dir", "direction", "axis", "pull", "up")
_POINTS = ("at_mm", "point_mm", "points_mm", "origin_mm", "center_mm", "centre_mm")
_WORDS = ("type", "kind", "name", "op", "material")  # never a selector, also when a tag has the same name
_SPELLED = ("setups",)  # directions of a param whose type is text
_KEYED = ("temps",)  # {face: temperature}: the keys are the selectors


class _Hit(NamedTuple):
    """A value in a call that stands on a model (see map_call)."""

    path: tuple[str | int, ...]
    what: str
    value: Any
    kinds: tuple[str, ...] = ()  # of a selector: what its param takes
    is_key: bool = False  # it is the last step of the path itself, a key


def _reads_as_a_model(selector: str, kinds: Sequence[str]) -> bool:
    """Whether an op without a model param would take a selector for a model or a file: one without a model, a part or a
    layer in front."""
    from cad_for_ai.core.execute import _names_a_model
    from cad_for_ai.core.refs import _depth0_find, split_model

    alone = split_model(selector)[0] is None and _depth0_find(selector, "/") < 0
    return alone and _names_a_model(selector, kinds)


def _on_a_model(node: Any, path: tuple[str | int, ...], value: Any, fronts: Collection[str] | None) -> Iterator[_Hit]:
    """Everything in a param value that stands on a model. node: the type of the param (None: free-form); fronts: as in
    map_call, or None when the op has a model param, on which every selector is."""
    from cad_for_ai.core.execute import _member_for, _names_a_model, _ref_for
    from cad_for_ai.core.refs import split_model
    from cad_for_ai.core.types import DIR_TOKENS

    members = () if node is None else node.args if node.kind == "union" else (node,)
    key = next(step for step in reversed(path) if isinstance(step, str))
    direction = key in _DIRECTIONS if node is None else any(m.kind == "dir3" for m in members)
    if isinstance(value, str):
        ref = None if node is None else _ref_for(node, value)
        if ref is not None and ref.entity:
            front, slash, _ = value.partition("/")
            here = fronts is None or (slash and front in fronts) or not _names_a_model(value, ref.kinds)
            what = "entity" if here and split_model(value)[0] is None else "other"
            yield _Hit(path, what, value, tuple(ref.kinds))
        elif ref is not None:
            if set(ref.kinds) - {"file", "outfile", "profile", "result"}:
                yield _Hit(path, "model", value)
        elif direction and value in DIR_TOKENS:
            yield _Hit(path, "dir", value)
        elif key in _SPELLED and (value in DIR_TOKENS or _three_numbers(value.split(","), "ratio") is not None):
            yield _Hit(path, "word", value)
        elif node is None and key == "dofs":
            yield _Hit(path, "axes", value)
        elif fronts is not None or (node is None and key in _WORDS):
            return  # a word; and a selector in an op without a model param names its model
        elif not any(m.kind in ("literal", "enum") and value in m.values for m in members):
            yield _Hit(path, "text", value)
    elif isinstance(value, Mapping):
        node = _member_for(node, value) if node is not None and node.kind == "union" else node
        named_nodes = {} if node is None else {name: sub for name, sub, _, _ in node.fields}
        each = node.args[0] if node is not None and node.kind == "dict" and node.args else None
        for name, item in value.items():
            if key in _KEYED:
                yield _Hit((*path, name), "entity" if split_model(name)[0] is None else "other", name, is_key=True)
            else:
                yield from _on_a_model(named_nodes.get(name, each), (*path, name), item, fronts)
    elif isinstance(value, (list, tuple)):
        what = "dir" if direction else "force" if key.endswith("_n") else "point" if key.endswith(_POINTS) else ""
        if node is None and key == "nominal_mm":  # of a bore; a size is one number
            what = "point"
        numbers = _three_numbers(value, {"force": "n", "point": "mm"}.get(what))
        if numbers is not None:
            if what:
                yield _Hit(path, what, numbers)
            return
        node = _member_for(node, value) if node is not None and node.kind == "union" else node
        of = node.args if node is not None and node.kind in ("list", "tuple") else ()
        for i, item in enumerate(value):
            sub = of[0] if len(of) == 1 else of[i] if i < len(of) else None
            yield from _on_a_model(sub, (*path, i), item, fronts)


def _three_numbers(value: Sequence[Any], unit: str | None) -> list[float] | None:
    """[x, y, z], also with quantities ("1 cm") of a unit; None when it is something else."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.units import convert

    if len(value) != 3 or any(isinstance(c, bool) or not isinstance(c, (int, float, str)) for c in value):
        return None
    if not any(isinstance(c, str) for c in value):
        return list(value)
    try:
        return None if unit is None else [convert(c, unit)[0] for c in value]
    except CadError:
        return None


def _register() -> None:
    for kind in BUILTIN_INTENT_KINDS:
        targets, params, near_policy, doc = BUILTIN_INTENT_SPECS[kind]
        register_intent_kind(
            kind,
            targets=targets,  # type: ignore[arg-type]
            params=params,
            doc=doc,
            near_policy=near_policy,  # type: ignore[arg-type]
        )


_register()
