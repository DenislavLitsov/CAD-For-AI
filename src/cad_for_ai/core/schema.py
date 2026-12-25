"""Schema generation and coercion (section 4.4): JSON Schema 2020-12 from op signatures, and typed parameters.

Supported annotations (anything else raises OpSpecError): bool int float str; Literal and Enum -> enum; X | None and
Optional[X]; unions of supported types -> anyOf in coercion order (exact matches: None, bool, Literal values, Dir3
tokens; then members whose JSON type matches, a quantity string tried on unit-annotated numbers; then str and Ref
members, all Ref members merged into one); list[T], tuple[T, ...], bare list; fixed tuples -> prefixItems;
dict[str, T] and bare dict; frozen dataclasses and TypedDict -> nested objects; Annotated[T, Unit | Range | Doc |
Ref] -> x-unit, bounds, description, x-ref. Descriptions come from the docstring "Args:" lines.

An op function carries its parameters as an inspect signature plus type hints; op loaders (composite ops) build such
a function (`__signature__` and `__annotations__` with typing objects) so coercion works the same for every op.
"""

from __future__ import annotations

import contextvars
import dataclasses
import difflib
import enum
import inspect
import json
import math
import re
import types as pytypes
import typing
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from cad_for_ai.core import types as ctypes
from cad_for_ai.core.errors import REF_SYNTAX_FIX, CadError
from cad_for_ai.core.types import DIR_TOKENS, Doc, Range, Ref, Unit

if TYPE_CHECKING:
    from cad_for_ai.core.op import OpSpec

__all__ = [
    "CURRENCY",
    "Analysis",
    "Docstring",
    "ParamInfo",
    "TypeNode",
    "analyze",
    "build_schema",
    "coerce",
    "describe_type",
    "given",
    "params_schema",
    "parse_docstring",
    "sig_line",
]

SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
SIG_MAX_CHARS = 159  # section 7.6: a signature line is shorter than 160 characters
SIG_MAX_TOKENS = 40  # section 9: a signature line is at most 40 tokens (render.estimate_tokens: bytes / 3.5)
SIG_BUDGET_CHARS = int(SIG_MAX_TOKENS * 3.5)  # 140 ASCII characters are 40 tokens
_DIR3_DOC: Doc = typing.get_args(ctypes.Dir3)[1]
_DIR_VECTORS: dict[str, tuple[float, float, float]] = {
    "+x": (1.0, 0.0, 0.0),
    "-x": (-1.0, 0.0, 0.0),
    "+y": (0.0, 1.0, 0.0),
    "-y": (0.0, -1.0, 0.0),
    "+z": (0.0, 0.0, 1.0),
    "-z": (0.0, 0.0, -1.0),
}
_PROFILE_RE = re.compile(r"^[a-z][a-z0-9_]*:[A-Za-z0-9_][A-Za-z0-9_.\-]*$")
_FEATURE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_SAVE_AS_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_MODEL_KINDS_OF_REFS = frozenset({"any", "mesh", "surface", "pointcloud", "brep", "sketch", "flat", "asm", "toolpath"})
_NONE_STRINGS = ("None", "null")
# Reserved names (4.3) that are options of a pipeline step (5.2), not call options of cad.call or the CLI.
_STEP_OPTIONS = ("repeat", "retries")

# settings.currency of the current call: money units accept "<n> <currency>" only (execute sets it per call).
CURRENCY: contextvars.ContextVar[str] = contextvars.ContextVar("cadforai_currency", default="USD")


class _Unsupported(Exception):
    pass


@dataclass(frozen=True)
class TypeNode:
    """A normalised annotation: what schema generation, coercion, describe and the op rules read."""

    kind: Literal[
        "bool", "int", "float", "str", "none", "literal", "enum", "list", "tuple", "dict", "object", "union", "dir3"
    ]
    args: tuple[TypeNode, ...] = ()  # union members; list/dict element; fixed tuple items
    values: tuple[Any, ...] = ()  # literal values; enum members
    unit: str | None = None  # Unit symbol on this node (numbers, and containers whose cells carry it)
    range: Range | None = None
    doc: str | None = None
    ref: Ref | None = None  # str nodes that are references
    variadic: bool = False  # tuple[T, ...]
    cls: Any = None  # Enum class, dataclass or TypedDict
    fields: tuple[tuple[str, TypeNode, bool, Any], ...] = ()  # objects: (name, node, required, default)
    bare: bool = False  # bare list / bare dict

    def units(self) -> set[str]:
        """Every Unit symbol in this node and its members."""
        found = {self.unit} if self.unit else set()
        for arg in self.args:
            found |= arg.units()
        for _, node, _, _ in self.fields:
            found |= node.units()
        return found

    def allows_none(self) -> bool:
        return self.kind == "none" or (self.kind == "union" and any(a.kind == "none" for a in self.args))

    def refs(self) -> list[Ref]:
        out = [self.ref] if self.ref is not None else []
        for arg in self.args:
            out += arg.refs()
        return out


@dataclass(frozen=True)
class Docstring:
    """A parsed op docstring: summary line, "Args:" descriptions, "Notes:" text and the section names found."""

    summary: str
    args: Mapping[str, str]
    notes: str
    sections: tuple[str, ...]
    arg_lines: Mapping[str, int] = field(default_factory=dict)  # name -> number of lines in its description


@dataclass(frozen=True)
class ParamInfo:
    """One op parameter after analysis."""

    name: str
    node: TypeNode
    required: bool
    default: Any
    doc: str
    annotation: Any  # the raw annotation (a string under `from __future__ import annotations`)


@dataclass(frozen=True)
class Analysis:
    """An analysed op function: parameters without ctx, docstring, whether it takes ctx, and the rule violations of
    section 4.3 that concern parameters (`type_problems`: unsupported or unresolvable annotations; `problems`: all
    of them, including documentation, reserved names, None defaults and unit suffixes)."""

    params: tuple[ParamInfo, ...]
    doc: Docstring
    takes_ctx: bool
    problems: tuple[str, ...]
    type_problems: tuple[str, ...]


# ---------------------------------------------------------------------------------------------------------------
# docstrings


def parse_docstring(doc: str | None) -> Docstring:
    """Split a Google-style docstring into summary, Args (one line per parameter; deeper-indented continuation lines
    are joined) and Notes."""
    text = inspect.cleandoc(doc or "")
    lines = text.splitlines()
    summary = lines[0].strip() if lines else ""
    sections: dict[str, list[str]] = {}
    order: list[str] = []
    current: str | None = None
    for line in lines[1:]:
        stripped = line.strip()
        if not line.startswith((" ", "\t")) and re.fullmatch(r"[A-Z][A-Za-z ]*:", stripped):
            current = stripped[:-1]
            sections[current] = []
            order.append(current)
            continue
        if current is not None:
            sections[current].append(line)
    args: dict[str, str] = {}
    counts: dict[str, int] = {}
    base: int | None = None
    last: str | None = None
    for line in sections.get("Args", []):
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        match = re.match(r"^\s*\**([A-Za-z_][A-Za-z0-9_]*)\s*(?:\([^)]*\))?\s*:(.*)$", line)
        if match and (base is None or indent <= base):
            base = indent if base is None else base
            last = match.group(1)
            args[last] = match.group(2).strip()
            counts[last] = 1
        elif last is not None:
            args[last] = (args[last] + " " + line.strip()).strip()
            counts[last] += 1
    notes = "\n".join(line.strip() for line in sections.get("Notes", [])).strip()
    return Docstring(summary=summary, args=args, notes=notes, sections=tuple(order), arg_lines=counts)


# ---------------------------------------------------------------------------------------------------------------
# annotation analysis


def _is_union(hint: Any) -> bool:
    origin = typing.get_origin(hint)
    return origin is typing.Union or (hasattr(pytypes, "UnionType") and origin is pytypes.UnionType)


def _node(hint: Any) -> TypeNode:
    origin = typing.get_origin(hint)
    if origin is typing.Annotated:
        base, *meta = typing.get_args(hint)
        node = _node(base)
        unit = rng = doc = ref = None
        for item in meta:
            if isinstance(item, Unit):
                unit = item.symbol
            elif isinstance(item, Range):
                rng = item
            elif isinstance(item, Doc):
                doc = item.text
            elif isinstance(item, Ref):
                ref = item
        if doc is not None and doc == _DIR3_DOC.text:
            if node.kind != "tuple" or len(node.args) != 3 or any(a.kind not in ("float", "int") for a in node.args):
                raise _Unsupported("a Dir3 direction must annotate tuple[float, float, float]")
            node = TypeNode("dir3", args=node.args, doc=doc)
        if ref is not None:
            if node.kind != "str":
                raise _Unsupported("Ref annotates str only")
            node = dataclasses.replace(node, ref=ref)
        if unit is not None:
            node = _with_unit(node, unit)
        if rng is not None:
            node = _with_range(node, rng)
        if doc is not None and node.doc is None:
            node = dataclasses.replace(node, doc=doc)
        return node
    if _is_union(hint):
        members: list[TypeNode] = []
        for arg in typing.get_args(hint):
            sub = TypeNode("none") if arg is type(None) else _node(arg)
            members.extend(sub.args if sub.kind == "union" else (sub,))
        return TypeNode("union", args=tuple(members))
    if hint is type(None) or hint is None:
        return TypeNode("none")
    if hint is bool:
        return TypeNode("bool")
    if hint is int:
        return TypeNode("int")
    if hint is float:
        return TypeNode("float")
    if hint is str:
        return TypeNode("str")
    if origin is Literal:
        values = typing.get_args(hint)
        if not values or not all(isinstance(v, (str, int, float, bool)) for v in values):
            raise _Unsupported("Literal values must be str, int, float or bool")
        return TypeNode("literal", values=tuple(values))
    if isinstance(hint, type) and issubclass(hint, enum.Enum):
        return TypeNode("enum", values=tuple(hint), cls=hint)
    if hint is list or origin is list:
        args = typing.get_args(hint)
        if not args:
            return TypeNode("list", bare=True)
        return TypeNode("list", args=(_node(args[0]),))
    if hint is tuple or origin is tuple:
        args = typing.get_args(hint)
        if not args:
            return TypeNode("list", bare=True)
        if len(args) == 2 and args[1] is Ellipsis:
            return TypeNode("tuple", args=(_node(args[0]),), variadic=True)
        if args == ((),):
            raise _Unsupported("empty tuple types are not supported")
        return TypeNode("tuple", args=tuple(_node(a) for a in args))
    if hint is dict or origin is dict:
        args = typing.get_args(hint)
        if not args:
            return TypeNode("dict", bare=True)
        if args[0] is not str:
            raise _Unsupported("dict keys must be str")
        return TypeNode("dict", args=(_node(args[1]),))
    if isinstance(hint, type) and dataclasses.is_dataclass(hint):
        if not hint.__dataclass_params__.frozen:  # type: ignore[attr-defined]
            raise _Unsupported(f"dataclass {hint.__name__} must be frozen")
        hints = typing.get_type_hints(hint, include_extras=True)
        fields_: list[tuple[str, TypeNode, bool, Any]] = []
        for f in dataclasses.fields(hint):
            if not f.init:
                continue
            required = f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
            default = None if required else (f.default if f.default is not dataclasses.MISSING else f.default_factory())
            fields_.append((f.name, _node(hints[f.name]), required, default))
        return TypeNode("object", cls=hint, fields=tuple(fields_))
    if isinstance(hint, type) and typing.is_typeddict(hint):
        hints = typing.get_type_hints(hint, include_extras=True)
        required_keys = getattr(hint, "__required_keys__", frozenset())
        return TypeNode(
            "object",
            cls=hint,
            fields=tuple((name, _node(h), name in required_keys, None) for name, h in hints.items()),
        )
    raise _Unsupported(f"unsupported annotation {_hint_text(hint)}")


def _hint_text(hint: Any) -> str:
    return getattr(hint, "__name__", None) or repr(hint).replace("typing.", "")


def _with_unit(node: TypeNode, unit: str) -> TypeNode:
    if node.kind in ("float", "int"):
        return dataclasses.replace(node, unit=unit)
    if node.kind in ("list", "tuple", "dict", "union"):
        args = tuple(_with_unit(a, unit) if a.kind not in ("str", "none", "literal", "bool") else a for a in node.args)
        return dataclasses.replace(node, args=args, unit=unit)
    if node.kind == "str":
        return dataclasses.replace(node, unit=unit)  # an expression whose value is in `unit`
    raise _Unsupported(f"Unit({unit!r}) annotates numbers, lists or tuples of numbers, or str | list[list[float]]")


def _with_range(node: TypeNode, rng: Range) -> TypeNode:
    if node.kind in ("float", "int"):
        return dataclasses.replace(node, range=rng)
    if node.kind in ("list", "tuple", "union"):
        return dataclasses.replace(
            node,
            args=tuple(_with_range(a, rng) if a.kind in ("float", "int", "list", "tuple") else a for a in node.args),
        )
    raise _Unsupported("Range annotates numbers")


def _annotation_has_none(raw: Any) -> bool:
    """True when a raw annotation (a string under future annotations, or an object) spells out None/Optional."""
    if isinstance(raw, str):
        try:
            tree = ast_parse(raw)
        except SyntaxError:
            return "None" in raw or "Optional" in raw
        return _ast_has_none(tree)
    if _is_union(raw):
        return any(a is type(None) for a in typing.get_args(raw))
    if typing.get_origin(raw) is typing.Annotated:
        return _annotation_has_none(typing.get_args(raw)[0])
    return raw is None or raw is type(None)


def ast_parse(text: str) -> Any:
    import ast

    return ast.parse(text, mode="eval").body


def _ast_has_none(node: Any) -> bool:
    import ast

    if isinstance(node, ast.Constant) and node.value is None:
        return True
    if isinstance(node, ast.Name) and node.id == "None":
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _ast_has_none(node.left) or _ast_has_none(node.right)
    if isinstance(node, ast.Subscript):
        target = node.value
        name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
        if name == "Optional":
            return True
        if name == "Union":
            elts = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
            return any(_ast_has_none(e) for e in elts)
        if name == "Annotated":
            first = node.slice.elts[0] if isinstance(node.slice, ast.Tuple) else node.slice
            return _ast_has_none(first)
    return False


_ANALYSIS: dict[Any, Analysis] = {}


def analyze(func: Callable[..., Any]) -> Analysis:
    """Analyse an op function (memoised per function): parameters without ctx, docstring and every rule violation
    of section 4.3 that concerns parameters (unsupported types, *args/**kwargs, positional-only, reserved names, None
    defaults without "| None", missing annotations, undocumented parameters, unit suffixes)."""
    cached = _ANALYSIS.get(func)
    if cached is not None:
        return cached
    from cad_for_ai.core.op import RESERVED_PARAMS
    from cad_for_ai.core.units import suffix_of

    problems: list[str] = []
    type_problems: list[str] = []
    doc = parse_docstring(getattr(func, "__doc__", None))
    try:
        sig = inspect.signature(func)
    except (TypeError, ValueError) as exc:
        result = Analysis((), doc, False, (f"no signature: {exc}",), (f"no signature: {exc}",))
        _ANALYSIS[func] = result
        return result
    try:
        hints = typing.get_type_hints(func, include_extras=True)
    except Exception as exc:  # noqa: BLE001 - NameError, TypeError, ... from unresolvable annotations
        hints = {}
        type_problems.append(f"annotations cannot be resolved ({type(exc).__name__}: {exc})")
    params: list[ParamInfo] = []
    takes_ctx = False
    for index, p in enumerate(sig.parameters.values()):
        if index == 0 and p.name == "ctx":
            takes_ctx = True
            continue
        if p.kind is p.VAR_POSITIONAL:
            problems.append(f"*{p.name}: ops take no *args")
            continue
        if p.kind is p.VAR_KEYWORD:
            problems.append(f"**{p.name}: ops take no **kwargs")
            continue
        if p.kind is p.POSITIONAL_ONLY:
            problems.append(f"{p.name}: parameters must be keyword-able (no positional-only)")
        if p.name in RESERVED_PARAMS:
            problems.append(f"{p.name}: reserved parameter name (call options and injected params)")
        if p.name == "ctx":
            problems.append("ctx must be the first parameter")
            continue
        if p.annotation is inspect.Parameter.empty:
            type_problems.append(f"{p.name}: missing type annotation")
            continue
        if p.name not in hints:
            continue  # unresolvable annotations: reported once above
        try:
            node = _node(hints[p.name])
        except _Unsupported as exc:
            type_problems.append(f"{p.name}: {exc}")
            continue
        required = p.default is inspect.Parameter.empty
        default = None if required else p.default
        if not required and default is None and not _annotation_has_none(p.annotation):
            problems.append(f"{p.name}: a default of None needs '| None' in the annotation")
        if not required and default is not None:
            try:
                _check_default(node, default)
            except _CoerceProblem as exc:
                problems.append(f"{p.name}: the default {default!r} does not fit the annotation ({exc.msg})")
        _suffix_problems(p.name, node, suffix_of, problems)
        if p.name not in doc.args:
            problems.append(f"{p.name}: not documented in the docstring Args: section")
        params.append(ParamInfo(p.name, node, required, default, doc.args.get(p.name, ""), p.annotation))
    for name in doc.args:
        if name != "ctx" and name not in sig.parameters:
            problems.append(f"docstring Args: documents {name!r}, which is not a parameter")
    result = Analysis(tuple(params), doc, takes_ctx, tuple(type_problems + problems), tuple(type_problems))
    _ANALYSIS[func] = result
    return result


def _own_units(node: TypeNode) -> set[str]:
    """The Unit symbols of a value itself: the node, its list, tuple and dict items and its union members, but not
    the fields of nested objects (each field name carries its own suffix)."""
    found = {node.unit} if node.unit else set()
    for arg in node.args:
        found |= _own_units(arg)
    return found


def _suffix_problems(name: str, node: TypeNode, suffix_of: Callable[[str], str | None], problems: list[str]) -> None:
    """The unit suffix rule (4.2) for a parameter, then recursively for the fields of its nested objects (frozen
    dataclasses and TypedDicts: `spec.d_mm`)."""
    field = name.rsplit(".", 1)[-1]
    suffix = suffix_of(field)
    units_found = _own_units(node)
    # An explicitly annotated rate can use its complete unit as the parameter name
    # (mm_per_px). Keep ordinary names and unannotated parameters on the usual rule.
    if "_per_" in field and field in units_found:
        suffix = field
    if suffix is not None and suffix not in units_found:
        problems.append(f"{name}: the name ends in _{suffix} but the annotation has no Unit('{suffix}')")
    for unit in sorted(units_found):
        if unit != suffix:
            problems.append(f"{name}: annotated Unit('{unit}') but the name does not end in _{unit}")
    _field_problems(name, node, suffix_of, problems)


def _field_problems(name: str, node: TypeNode, suffix_of: Callable[[str], str | None], problems: list[str]) -> None:
    if node.kind == "object":
        for field_name, sub, _, _ in node.fields:
            _suffix_problems(f"{name}.{field_name}", sub, suffix_of, problems)
        return
    for arg in node.args:
        _field_problems(name, arg, suffix_of, problems)


# ---------------------------------------------------------------------------------------------------------------
# JSON Schema


def _order(members: Sequence[TypeNode]) -> list[TypeNode]:
    """Union members in coercion order: exact matches, then JSON-typed members, then str/Ref members."""
    exact = [m for m in members if m.kind in ("none", "bool", "literal", "enum")]
    dirs = [m for m in members if m.kind == "dir3"]
    typed = [m for m in members if m.kind in ("int", "float", "list", "tuple", "dict", "object")]
    strs = [m for m in members if m.kind == "str"]
    return exact + dirs + typed + strs


def _ref_schema(ref: Ref) -> dict[str, Any]:
    return {"kinds": list(ref.kinds), "entity": ref.entity, "many": ref.many}


def _merged_ref(refs: Sequence[Ref]) -> Ref:
    kinds: list[str] = []
    for r in refs:
        for k in r.kinds:
            if k not in kinds:
                kinds.append(k)
    return Ref(tuple(kinds), entity=any(r.entity for r in refs), many=all(r.many for r in refs))


def _schema(node: TypeNode) -> dict[str, Any]:
    k = node.kind
    out: dict[str, Any]
    if k == "bool":
        out = {"type": "boolean"}
    elif k == "int":
        out = {"type": "integer"}
    elif k == "float":
        out = {"type": "number"}
    elif k == "str":
        out = {"type": "string"}
        if node.ref is not None:
            out["x-ref"] = _ref_schema(node.ref)
    elif k == "none":
        out = {"type": "null"}
    elif k == "literal":
        out = {"enum": list(node.values)}
        if all(isinstance(v, str) for v in node.values):
            out = {"type": "string", **out}
    elif k == "enum":
        out = {"enum": [m.value for m in node.values]}
    elif k == "list":
        out = {"type": "array"}
        if not node.bare:
            out["items"] = _schema(node.args[0])
    elif k == "tuple":
        if node.variadic:
            out = {"type": "array", "items": _schema(node.args[0])}
        else:
            n = len(node.args)
            out = {"type": "array", "prefixItems": [_schema(a) for a in node.args], "minItems": n, "maxItems": n}
    elif k == "dir3":
        out = {"anyOf": _dir3_schemas()}
    elif k == "dict":
        out = {"type": "object"}
        if not node.bare:
            out["additionalProperties"] = _schema(node.args[0])
    elif k == "object":
        props = {name: _schema(sub) for name, sub, _, _ in node.fields}
        out = {"type": "object", "properties": props, "additionalProperties": False}
        req = [name for name, _, required, _ in node.fields if required]
        if req:
            out["required"] = req
    else:  # union
        members = _order(node.args)
        strs = [m for m in members if m.kind == "str"]
        refs = [m.ref for m in strs if m.ref is not None]
        schemas: list[dict[str, Any]] = []
        for m in members:
            if m.kind == "str":
                continue
            if m.kind == "dir3":
                schemas.extend(_dir3_schemas())
            else:
                schemas.append(_schema(m))
        if strs:
            s: dict[str, Any] = {"type": "string"}
            if refs:
                s["x-ref"] = _ref_schema(_merged_ref(refs))
            schemas.append(s)
        out = schemas[0] if len(schemas) == 1 else {"anyOf": schemas}
    if node.range is not None and k in ("int", "float"):
        r = node.range
        if r.ge is not None:
            out["minimum"] = r.ge
        if r.gt is not None:
            out["exclusiveMinimum"] = r.gt
        if r.le is not None:
            out["maximum"] = r.le
        if r.lt is not None:
            out["exclusiveMaximum"] = r.lt
    return out


def _dir3_schemas() -> list[dict[str, Any]]:
    number = {"type": "number"}
    return [
        {"type": "string", "enum": list(DIR_TOKENS)},
        {"type": "array", "prefixItems": [number, number, number], "minItems": 3, "maxItems": 3},
    ]


def _json_default(value: Any) -> Any:
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, tuple):
        return [_json_default(v) for v in value]
    if isinstance(value, list):
        return [_json_default(v) for v in value]
    if isinstance(value, Mapping):
        return {str(k): _json_default(v) for k, v in value.items()}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _json_default(getattr(value, f.name)) for f in dataclasses.fields(value)}
    return value


def _param_schema(p: ParamInfo) -> dict[str, Any]:
    out = _schema(p.node)
    if p.node.unit is not None:
        out["x-unit"] = p.node.unit
    description = p.doc or p.node.doc
    if description:
        out["description"] = description
    if not p.required:
        out["default"] = _json_default(p.default)
    return out


def params_schema(func: Callable[..., Any]) -> dict[str, Any]:
    """The JSON Schema 2020-12 object of `func`'s parameters (ctx excluded), from
    typing.get_type_hints(include_extras=True). Raises OpSpecError listing every unsupported annotation."""
    analysis = analyze(func)
    if analysis.type_problems:
        from cad_for_ai.core.op import OpSpecError

        raise OpSpecError(getattr(func, "__qualname__", repr(func)), analysis.type_problems)
    return build_schema(analysis.params)


def build_schema(
    params: Sequence[ParamInfo], *, inject_feature: bool = False, called: str | None = None
) -> dict[str, Any]:
    """The object schema of analysed parameters; inject_feature adds the optional `feature` and `save_as` of
    producing ops, `called` says what the result is called without save_as."""
    props = {p.name: _param_schema(p) for p in params}
    if inject_feature:
        props["feature"] = {
            "type": "string",
            "pattern": _FEATURE_RE.pattern,
            "description": "feature id of the produced entities (default: <op short><n>)",
        }
        props["save_as"] = {
            "type": "string",
            "pattern": _SAVE_AS_RE.pattern,
            "description": "workspace name for the produced model" + (f" (default: {called})" if called else ""),
        }
    out: dict[str, Any] = {"$schema": SCHEMA_DIALECT, "type": "object", "properties": props}
    req = [p.name for p in params if p.required]
    if req:
        out["required"] = req
    out["additionalProperties"] = False
    return out


# ---------------------------------------------------------------------------------------------------------------
# coercion


class _CoerceProblem(Exception):
    def __init__(
        self,
        code: str,
        msg: str,
        *,
        allowed: Sequence[Any] | None = None,
        did_you_mean: Sequence[str] = (),
        retry: Mapping[str, Any] | None = None,
        fix: str | None = None,
    ) -> None:
        super().__init__(msg)
        self.code = code
        self.msg = msg
        self.allowed = list(allowed) if allowed is not None else None
        self.did_you_mean = list(did_you_mean)
        self.retry = dict(retry) if retry is not None else None
        self.fix = fix


@dataclass
class _State:
    notes: list[str]
    currency: str
    has_model: bool
    param: str = ""


def _type_label(node: TypeNode) -> str:
    return describe_type(node)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _plain(value: Any) -> Any:
    """numpy scalars and arrays to Python values (coercion accepts what numpy users pass)."""
    mod = type(value).__module__
    if mod == "numpy" or mod.startswith("numpy."):
        tolist = getattr(value, "tolist", None)
        if callable(tolist):
            return tolist()
    return value


def _number(node: TypeNode, value: Any, st: _State, path: str) -> float | int:
    value = _plain(value)
    note = None
    if isinstance(value, str):
        text = value.strip()
        if node.unit is not None:
            from cad_for_ai.core.units import convert

            try:
                number, note = convert(text, node.unit, currency=st.currency)
            except CadError as err:
                raise _CoerceProblem(
                    err.code, f"{path}: {err.msg}", did_you_mean=err.did_you_mean, fix=err.fix
                ) from None
        else:
            try:
                number = float(text)
            except ValueError:
                raise _CoerceProblem(
                    "E_PARAM_TYPE", f"{path}: expected {_type_label(node)}, got {_brief(value)}"
                ) from None
    elif _is_number(value):
        number = value
    else:
        raise _CoerceProblem("E_PARAM_TYPE", f"{path}: expected {_type_label(node)}, got {_brief(value)}")
    if isinstance(number, float) and not math.isfinite(number):
        raise _CoerceProblem("E_PARAM_RANGE", f"{path}: must be a finite number, got {number}")
    if node.kind == "int":
        if isinstance(number, float):
            if not number.is_integer():
                raise _CoerceProblem("E_PARAM_TYPE", f"{path}: expected an integer, got {_brief(value)}")
            number = int(number)
    else:
        number = float(number)
    if node.range is not None:
        _check_range(node.range, number, path)
    if note is not None:
        st.notes.append(f"{path}: {note}")
    return number


def _check_range(r: Range, number: float, path: str) -> None:
    bad = []
    if r.ge is not None and not number >= r.ge:
        bad.append(f">= {r.ge:g}")
    if r.gt is not None and not number > r.gt:
        bad.append(f"> {r.gt:g}")
    if r.le is not None and not number <= r.le:
        bad.append(f"<= {r.le:g}")
    if r.lt is not None and not number < r.lt:
        bad.append(f"< {r.lt:g}")
    if bad:
        lo = r.ge if r.ge is not None else r.gt
        hi = r.le if r.le is not None else r.lt
        raise _CoerceProblem(
            "E_PARAM_RANGE",
            f"{path}: must be {' and '.join(bad)}, got {number:g}",
            allowed=[lo, hi],
            fix=f"pass {path} {' and '.join(bad)}",
        )


def _brief(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 40 else text[:37] + "..."


def _check_ref(ref: Ref, value: str, st: _State, path: str) -> str:
    from cad_for_ai.core import refs

    kinds = set(ref.kinds)
    try:
        if ref.entity:
            refs.parse_entity_value(value, has_model=st.has_model, kinds=ref.kinds)
        elif kinds <= {"profile"}:
            if not _PROFILE_RE.match(value):
                raise _CoerceProblem(
                    "E_REF_SYNTAX",
                    f"{path}: expected a profile ref <kind>:<id> such as material:pla, got {_brief(value)}",
                    fix="list profiles with: cadforai profile ls",
                )
        elif kinds <= {"result"}:
            parsed = refs.parse_model_ref(value)
            if parsed.kind != "result":
                raise _CoerceProblem(
                    "E_REF_SYNTAX", f"{path}: expected a result ref r:<id>[.path], got {_brief(value)}"
                )
        elif kinds <= {"file", "outfile"}:
            if not value.strip():
                raise _CoerceProblem("E_PARAM_TYPE", f"{path}: expected a file path")
        elif "profile" in kinds and _PROFILE_RE.match(value) and not value.startswith(("fixture:", "r:", "file:")):
            pass
        else:
            refs.parse_model_ref(value)
    except CadError as err:
        raise _CoerceProblem(err.code, f"{path}: {err.msg}", fix=err.fix) from None
    return value


def _is_model(value: Any) -> bool:
    import sys

    mod = sys.modules.get("cad_for_ai.kernel.model")
    return mod is not None and isinstance(value, mod.Model)


def _str(node: TypeNode, value: Any, st: _State, path: str) -> Any:
    if node.ref is not None and not node.ref.entity and _is_model(value) and set(node.ref.kinds) & _MODEL_KINDS_OF_REFS:
        return value
    if not isinstance(value, str):
        raise _CoerceProblem("E_PARAM_TYPE", f"{path}: expected {_type_label(node)}, got {_brief(value)}")
    if node.ref is not None:
        return _check_ref(node.ref, value, st, path)
    return value


def _literal(node: TypeNode, value: Any, path: str) -> Any:
    for v in node.values:
        if value == v and type(value) is type(v):
            return v
        if isinstance(v, float) and _is_number(value) and float(value) == v:
            return v
    raise _literal_problem(node, value, path)


def _literal_problem(node: TypeNode, value: Any, path: str) -> _CoerceProblem:
    """An enum value outside the Literal/Enum: the values are listed once, in `allowed` (error envelopes stay
    within 120 tokens, section 9), with did_you_mean and a retry patch when one value is close."""
    values = [m.value if isinstance(m, enum.Enum) else m for m in node.values]
    texts = [str(v) for v in values]
    close = difflib.get_close_matches(str(value), texts, n=3, cutoff=0.6) if isinstance(value, str) else []
    retry = {path: next(v for v in values if str(v) == close[0])} if len(close) == 1 and "." not in path else None
    return _CoerceProblem(
        "E_PARAM_RANGE",
        f"{path}: {_brief(value)} is not an allowed value",
        allowed=values,
        did_you_mean=close,
        retry=retry,
        fix=f"use {close[0]}" if len(close) == 1 else "pass one of the values in allowed",
    )


def _enum(node: TypeNode, value: Any, path: str) -> Any:
    cls = node.cls
    if isinstance(value, cls):
        return value
    for member in node.values:
        if value == member.value or (isinstance(value, str) and value == member.name):
            return member
    raise _literal_problem(node, value, path)


def _dir3(node: TypeNode, value: Any, st: _State, path: str) -> tuple[float, float, float]:
    value = _plain(value)
    if isinstance(value, str):
        token = value.strip()
        if token in _DIR_VECTORS:
            return _DIR_VECTORS[token]
        raise _CoerceProblem(
            "E_PARAM_RANGE",
            f"{path}: {_brief(value)} is not a direction ({' '.join(DIR_TOKENS)} or [x,y,z])",
            allowed=list(DIR_TOKENS),
        )
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise _CoerceProblem("E_PARAM_TYPE", f"{path}: expected a direction token or [x, y, z], got {_brief(value)}")
    vec = [_number(TypeNode("float"), v, st, f"{path}[{i}]") for i, v in enumerate(value)]
    norm = math.sqrt(sum(c * c for c in vec))
    if norm == 0 or not math.isfinite(norm):
        raise _CoerceProblem("E_PARAM_RANGE", f"{path}: the direction [0, 0, 0] has no length")
    return (vec[0] / norm, vec[1] / norm, vec[2] / norm)


def _coerce(node: TypeNode, value: Any, st: _State, path: str) -> Any:
    k = node.kind
    if k == "union":
        return _union(node, value, st, path)
    if k == "none":
        if value is None or value in _NONE_STRINGS:
            return None
        raise _CoerceProblem("E_PARAM_TYPE", f"{path}: expected null, got {_brief(value)}")
    if k == "bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value in ("true", "false", "True", "False"):
            return value in ("true", "True")
        raise _CoerceProblem("E_PARAM_TYPE", f"{path}: expected true or false, got {_brief(value)}")
    if k in ("int", "float"):
        return _number(node, value, st, path)
    if k == "str":
        return _str(node, value, st, path)
    if k == "literal":
        return _literal(node, value, path)
    if k == "enum":
        return _enum(node, value, path)
    if k == "dir3":
        return _dir3(node, value, st, path)
    if k in ("list", "tuple"):
        value = _plain(value)
        if not isinstance(value, (list, tuple)):
            raise _CoerceProblem("E_PARAM_TYPE", f"{path}: expected {_type_label(node)}, got {_brief(value)}")
        if node.bare:
            return list(value)
        if k == "tuple" and not node.variadic:
            if len(value) != len(node.args):
                raise _CoerceProblem("E_PARAM_TYPE", f"{path}: expected {len(node.args)} items, got {len(value)}")
            return tuple(_coerce(a, v, st, f"{path}[{i}]") for i, (a, v) in enumerate(zip(node.args, value)))
        items = [_coerce(node.args[0], v, st, f"{path}[{i}]") for i, v in enumerate(value)]
        return tuple(items) if k == "tuple" else items
    if k == "dict":
        if not isinstance(value, Mapping):
            raise _CoerceProblem("E_PARAM_TYPE", f"{path}: expected an object, got {_brief(value)}")
        if node.bare:
            return dict(value)
        out = {}
        for key, v in value.items():
            if not isinstance(key, str):
                raise _CoerceProblem("E_PARAM_TYPE", f"{path}: object keys must be strings")
            out[key] = _coerce(node.args[0], v, st, f"{path}.{key}")
        return out
    if k == "object":
        return _object(node, value, st, path)
    raise _CoerceProblem("E_PARAM_TYPE", f"{path}: unsupported type")


def _object(node: TypeNode, value: Any, st: _State, path: str) -> Any:
    if dataclasses.is_dataclass(value) and isinstance(value, node.cls):
        return value
    if not isinstance(value, Mapping):
        raise _CoerceProblem(
            "E_PARAM_TYPE", f"{path}: expected an object with keys {', '.join(f[0] for f in node.fields)}"
        )
    names = [f[0] for f in node.fields]
    unknown = [key for key in value if key not in names]
    if unknown:
        close = difflib.get_close_matches(str(unknown[0]), names, n=3, cutoff=0.6)
        raise _CoerceProblem(
            "E_PARAM_UNKNOWN", f"{path}: unknown key {unknown[0]!r}", allowed=names, did_you_mean=close
        )
    out: dict[str, Any] = {}
    for name, sub, required, _ in node.fields:
        if name in value:
            out[name] = _coerce(sub, value[name], st, f"{path}.{name}")
        elif required:
            raise _CoerceProblem("E_PARAM_MISSING", f"{path}: missing key {name!r}", allowed=names)
    if dataclasses.is_dataclass(node.cls):
        return node.cls(**out)
    return out


def _union(node: TypeNode, value: Any, st: _State, path: str) -> Any:
    members = _order(node.args)
    value = _plain(value)
    # (1) exact matches: None, bool, Literal values, Enum values, Dir3 tokens
    for m in members:
        if m.kind == "none" and (value is None or value in _NONE_STRINGS):
            return None
        if m.kind == "bool" and isinstance(value, bool):
            return value
        if m.kind == "literal":
            try:
                return _literal(m, value, path)
            except _CoerceProblem:
                pass
        if m.kind == "enum":
            try:
                return _enum(m, value, path)
            except _CoerceProblem:
                pass
        if m.kind == "dir3" and isinstance(value, str) and value.strip() in _DIR_VECTORS:
            return _DIR_VECTORS[value.strip()]
    first_error: _CoerceProblem | None = None
    # (2) members whose JSON type matches, in declared order; quantity strings on unit-annotated numbers
    for m in node.args:
        if m.kind in ("int", "float"):
            if _is_number(value) or (isinstance(value, str) and _looks_quantity(value, unit=m.unit is not None)):
                try:
                    return _number(m, value, st, path)
                except _CoerceProblem as exc:
                    first_error = first_error or exc
        elif (m.kind in ("list", "tuple", "dir3") and isinstance(value, (list, tuple))) or (
            m.kind in ("dict", "object") and isinstance(value, Mapping)
        ):
            try:
                return _coerce(m, value, st, path)
            except _CoerceProblem as exc:
                first_error = first_error or exc
    # (3) str and Ref members (all Ref members merged into one)
    strs = [m for m in members if m.kind == "str"]
    if strs and (isinstance(value, str) or _is_model(value)):
        refs_ = [m.ref for m in strs if m.ref is not None]
        plain = [m for m in strs if m.ref is None]
        if plain and isinstance(value, str):
            return value
        merged = TypeNode("str", ref=_merged_ref(refs_))
        return _str(merged, value, st, path)
    if first_error is not None:
        raise first_error
    if isinstance(value, str):
        literals = [m for m in members if m.kind in ("literal", "enum")]
        if literals and not strs and not any(m.kind in ("int", "float") for m in members):
            raise _literal_problem(literals[0], value, path)
    raise _CoerceProblem("E_PARAM_TYPE", f"{path}: expected {_type_label(node)}, got {_brief(value)}")


def _looks_quantity(text: str, *, unit: bool) -> bool:
    """A number, or (for unit-annotated members) a number followed by a unit."""
    number = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
    pattern = rf"^\s*{number}\s*\S.*$" if unit else rf"^\s*{number}\s*$"
    return re.match(pattern, text) is not None or (unit and re.match(rf"^\s*{number}\s*$", text) is not None)


def _check_default(node: TypeNode, default: Any) -> None:
    st = _State(notes=[], currency="USD", has_model=True)
    _coerce(node, default, st, "default")


def _typed_params(spec: OpSpec) -> tuple[list[ParamInfo] | None, bool]:
    """(params, has_model) of an op; params is None when the op accepts any parameters (stubs of unknown ops)."""
    target = getattr(spec.func, "__cadforai_typed__", spec.func)
    if target is None:
        return None, False
    params = list(analyze(target).params)
    # An assembly also supplies the implicit model for part-qualified entity selectors.
    return params, any(
        p.name == "model" or (p.name == "asm" and p.node.ref and p.node.ref.kinds == ("asm",)) for p in params
    )


def given(spec: OpSpec, raw: Mapping[str, Any]) -> dict[str, Any]:
    """The parameters of a call (or configured defaults) without those that are null. Agents often write every optional
    parameter, the unused ones as null: that is the same call as the one without them. Only a parameter that takes null
    and has another default (gen.bracket holes: null drills none, the default is M4) keeps it: there it is a choice."""
    infos = {p.name: p for p in _typed_params(spec)[0] or ()}

    def unused(p: ParamInfo, value: Any) -> bool:
        if p.node.allows_none():
            open_ = p.default is None and not p.required
            return open_ and (value is None or (isinstance(value, str) and value in _NONE_STRINGS))
        return value is None

    return {name: value for name, value in raw.items() if name not in infos or not unused(infos[name], value)}


def coerce(
    spec: OpSpec, raw: Mapping[str, Any], defaults: Mapping[str, Any], *, filled: set[str] | None = None
) -> tuple[dict[str, Any], list[str]]:
    """Typed parameters and the meta.converted notes ("thickness_mm: 0.25 in -> 6.35").

    Reads null as "not given" (`given`), applies `defaults` (skipping members of an exclusive group when another member
    is explicit), converts units, checks ranges, enums, unions and reference syntax, and collects ALL problems into one
    CadError (msg joined with "; ", `allowed` per parameter). Op defaults fill the remaining parameters; producing ops
    also get `feature` and `save_as` (validated) in the returned mapping. `filled`, when given, receives the names of
    the parameters that took their value from `defaults` (Ctx.defaulted).
    """
    from cad_for_ai.core.op import RESERVED_PARAMS

    params, has_model = _typed_params(spec)
    st = _State(notes=[], currency=CURRENCY.get(), has_model=has_model)
    problems: list[tuple[str, _CoerceProblem]] = []
    typed: dict[str, Any] = {}
    injected = ("feature", "save_as") if spec.produces is not None else ()
    if params is None:
        return {k: v for k, v in raw.items()}, []
    raw, defaults = given(spec, raw), given(spec, defaults)
    by_name = {p.name: p for p in params}
    names = list(by_name)
    # unknown parameters and call options passed as parameters
    for key, value in raw.items():
        if key in by_name or key in injected:
            continue
        if key in ("feature", "save_as"):
            problems.append(
                (
                    key,
                    _CoerceProblem(
                        "E_PARAM_UNKNOWN",
                        f"'{key}' applies to ops that produce a model; {spec.name} produces none",
                        fix=f"drop {key}",
                    ),
                )
            )
            continue
        if key in _STEP_OPTIONS:
            problems.append(
                (
                    key,
                    _CoerceProblem(
                        "E_PARAM_UNKNOWN",
                        f"'{key}' is a pipeline step option, not a parameter of {spec.name}",
                        fix=f"set {key} on a pipeline step (cadforai run), next to its op and with",
                    ),
                )
            )
            continue
        if key in RESERVED_PARAMS:
            problems.append(
                (
                    key,
                    _CoerceProblem(
                        "E_PARAM_UNKNOWN",
                        f"'{key}' is a call option, not a parameter of {spec.name}",
                        fix=f"pass {key} as a call option (cad.call(..., {key}=...) or the CLI flag)",
                    ),
                )
            )
            continue
        close = difflib.get_close_matches(key, names, n=3, cutoff=0.6)
        retry = {close[0]: value} if len(close) == 1 and _jsonable(value) else None
        problems.append(
            (
                key,
                _CoerceProblem(
                    "E_PARAM_UNKNOWN",
                    f"unknown param '{key}'",
                    did_you_mean=close,
                    retry=retry,
                    allowed=None if close else names,
                    fix=f"rename to {close[0]}" if len(close) == 1 else f"use the parameter names of {spec.name}",
                ),
            )
        )
    # exclusive groups: two explicit members conflict; defaults never fill a group with an explicit member
    blocked: set[str] = set()
    filled_from_defaults: dict[str, Any] = {}
    for group in spec.exclusive:
        explicit = [name for name in group if name in raw]
        if len(explicit) > 1:
            problems.append(
                (
                    explicit[1],
                    _CoerceProblem(
                        "E_PARAM_CONFLICT",
                        f"{' and '.join(explicit)} exclude each other",
                        allowed=list(group),
                        fix=f"pass only one of {', '.join(group)}",
                    ),
                )
            )
        if explicit:
            blocked.update(name for name in group if name not in explicit)
        else:
            candidates = [name for name in group if name in defaults]
            if candidates:
                filled_from_defaults[candidates[0]] = defaults[candidates[0]]
                blocked.update(name for name in group if name != candidates[0])
    grouped = {name for group in spec.exclusive for name in group}
    for p in params:
        source = None
        if p.name in raw:
            value, source = raw[p.name], "explicit"
        elif p.name in filled_from_defaults:
            value, source = filled_from_defaults[p.name], "default"
        elif p.name in defaults and p.name not in grouped and p.name not in blocked:
            value, source = defaults[p.name], "default"
        if source is None:
            if p.name in blocked:
                if p.node.allows_none():
                    typed[p.name] = None
                continue
            if p.required:
                problems.append(
                    (
                        p.name,
                        _CoerceProblem(
                            "E_PARAM_MISSING",
                            f"missing required param '{p.name}' ({describe_type(p.node)})",
                            fix=f"pass {p.name}",
                        ),
                    )
                )
                continue
            typed[p.name] = _coerced_default(p, st)
            continue
        st.param = p.name
        if source == "default" and filled is not None:
            filled.add(p.name)
        try:
            typed[p.name] = _coerce(p.node, value, st, p.name)
        except _CoerceProblem as exc:
            problems.append((p.name, _with_list_retry(p, value, exc, st)))
    for name in injected:
        if name in raw and raw[name] is not None:
            value = raw[name]
            pattern = _FEATURE_RE if name == "feature" else _SAVE_AS_RE
            if not isinstance(value, str) or not pattern.match(value):
                what = "[a-z][a-z0-9_]*" if name == "feature" else "[a-z][a-z0-9_-]{0,63}"
                problems.append(
                    (name, _CoerceProblem("E_PARAM_TYPE", f"{name}: must match {what}, got {_brief(value)}"))
                )
            else:
                typed[name] = value
    if problems:
        raise _combine(spec, problems)
    return typed, st.notes


def _coerced_default(p: ParamInfo, st: _State) -> Any:
    """An op default typed like a passed value (4.4: defaults apply before coercion): a Dir3 token becomes its
    vector, an int default of a float parameter a float, a list a fresh list. Conversion notes of defaults are not
    echoed (meta.converted lists what the caller passed); a default that does not coerce is passed as written."""
    if p.default is None:
        return None
    quiet = _State(notes=[], currency=st.currency, has_model=st.has_model, param=p.name)
    try:
        return _coerce(p.node, p.default, quiet, p.name)
    except (_CoerceProblem, CadError, TypeError, ValueError):
        return p.default


def _with_list_retry(p: ParamInfo, value: Any, problem: _CoerceProblem, st: _State) -> _CoerceProblem:
    """A single item where the parameter takes a list (`at_mm=[15,0]` for list[Point2], `vertices="e0.p1"` for
    list[str] | Literal["all"]): when the value wrapped in a list coerces, the problem gets the unambiguous retry
    patch {param: [value]} (4.8)."""
    if problem.retry is not None or value is None or not _jsonable(value):
        return problem
    lists = [p.node] if p.node.kind in ("list", "tuple") else [m for m in p.node.args if m.kind in ("list", "tuple")]
    if not any(m.kind == "list" or m.variadic for m in lists):
        return problem
    trial = _State(notes=[], currency=st.currency, has_model=st.has_model, param=p.name)
    try:
        _coerce(p.node, [value], trial, p.name)
    except (_CoerceProblem, CadError, TypeError, ValueError):
        return problem
    listed = json.dumps([value], separators=(",", ":"), ensure_ascii=True)
    listed = listed if len(listed) <= 60 else listed[:57] + "..."
    problem.retry = {p.name: [value]}
    problem.msg += f" (the parameter takes a list: {listed})"
    problem.fix = f"wrap the value in a list: {p.name}={listed}"
    return problem


def _jsonable(value: Any) -> bool:
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return False
    return True


def _combine(spec: OpSpec, problems: list[tuple[str, _CoerceProblem]]) -> CadError:
    if len(problems) == 1:
        name, p = problems[0]
        return CadError(
            p.code,
            p.msg,
            p.fix or _default_fix(p.code, spec),
            param=name,
            retry=p.retry,
            did_you_mean=p.did_you_mean,
            allowed=p.allowed,
        )
    params = [name for name, _ in problems]
    allowed = [{name: p.allowed} for name, p in problems if p.allowed is not None]
    retry: dict[str, Any] = {}
    for _, p in problems:
        retry.update(p.retry or {})
    did_you_mean: list[str] = []
    for _, p in problems:
        did_you_mean += [d for d in p.did_you_mean if d not in did_you_mean]
    return CadError(
        problems[0][1].code,
        "; ".join(p.msg for _, p in problems),
        f"fix every listed parameter of {spec.name} ({', '.join(dict.fromkeys(params))})",
        param=params[0] if len(set(params)) == 1 else None,
        retry=retry or None,
        did_you_mean=did_you_mean,
        allowed=allowed or None,
    )


def _default_fix(code: str, spec: OpSpec) -> str:
    return {
        "E_PARAM_TYPE": f"pass the type shown by cadforai describe {spec.name}",
        "E_PARAM_RANGE": "pass a value within allowed",
        "E_PARAM_MISSING": "pass the parameter named in param",
        "E_UNIT_DIMENSION": "use a unit of the dimension the name suffix states",
        "E_UNIT_UNKNOWN": "use a unit string listed by meta.units",
        "E_REF_SYNTAX": REF_SYNTAX_FIX,
    }.get(code, f"see cadforai describe {spec.name}")


# ---------------------------------------------------------------------------------------------------------------
# describe notation and signature lines


def describe_type(node: TypeNode) -> str:
    """The describe notation of a type: "float mm >0", "ray|sphere|layer", "SolidIn", "list[float] mm", "Dir3"."""
    k = node.kind
    if k in ("float", "int"):
        text = k
        if node.unit:
            text += f" {node.unit}"
        r = node.range
        if r is not None:
            for bound, sym in ((r.gt, ">"), (r.ge, ">="), (r.lt, "<"), (r.le, "<=")):
                if bound is not None:
                    text += f" {sym}{bound:g}"
        return text
    if k == "str":
        if node.ref is not None:
            return _ref_alias(node.ref)
        return "str" + (f" {node.unit}" if node.unit else "")
    if k == "bool":
        return "bool"
    if k == "none":
        return "None"
    if k in ("literal", "enum"):
        return "|".join(str(m.value if isinstance(m, enum.Enum) else m) for m in node.values)
    if k == "dir3":
        return "Dir3"
    if k == "list":
        if node.bare:
            return "list"
        inner = (
            describe_type(dataclasses.replace(node.args[0], unit=None))
            if node.args[0].unit
            else describe_type(node.args[0])
        )
        return f"list[{inner}]" + (f" {node.unit}" if node.unit else "")
    if k == "tuple":
        if node.variadic:
            inner = describe_type(dataclasses.replace(node.args[0], unit=None))
            return f"tuple[{inner}, ...]" + (f" {node.unit}" if node.unit else "")
        inner = ", ".join(describe_type(dataclasses.replace(a, unit=None)) for a in node.args)
        return f"tuple[{inner}]" + (f" {node.unit}" if node.unit else "")
    if k == "dict":
        return "dict" if node.bare else f"dict[str, {describe_type(node.args[0])}]"
    if k == "object":
        return getattr(node.cls, "__name__", "object")
    members = [m for m in node.args if m.kind != "none"]
    text = " | ".join(describe_type(m) for m in members)
    if len(members) < len(node.args):
        text += " | None"
    return text


_REF_ALIASES: dict[Ref, str] = {}


def _ref_alias(ref: Ref) -> str:
    if not _REF_ALIASES:
        for name in ctypes.__all__:
            obj = getattr(ctypes, name)
            if typing.get_origin(obj) is typing.Annotated:
                for meta in typing.get_args(obj)[1:]:
                    if isinstance(meta, Ref):
                        _REF_ALIASES.setdefault(meta, name)
    alias = _REF_ALIASES.get(ref)
    if alias is not None:
        return alias
    text = "|".join(ref.kinds)
    return f"ref({text})" if not ref.entity else f"entity({text})"


def _default_text(value: Any, node: TypeNode) -> str:
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, enum.Enum):
        return str(value.value)
    if isinstance(value, float):
        return repr(value) if not value.is_integer() else str(int(value)) if abs(value) < 1e15 else repr(value)
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(_json_default(value), separators=(",", ":"))
    text = str(value)
    return text if text.isascii() else json.dumps(text)  # signature lines stay ASCII


def _param_text(p: ParamInfo, config_defaults: Mapping[str, Any]) -> str:
    if p.required:
        return p.name
    node = p.node
    enum_node = node if node.kind in ("literal", "enum") else None
    if node.kind == "union":
        non_none = [m for m in node.args if m.kind != "none"]
        if len(non_none) == 1 and non_none[0].kind in ("literal", "enum"):
            enum_node = non_none[0]
    if p.default is None and p.name in config_defaults:
        return f"{p.name}=default"
    if enum_node is not None and p.default is not None:
        values = [str(m.value if isinstance(m, enum.Enum) else m) for m in enum_node.values]
        first = _default_text(p.default, node)
        rest = [v for v in values if v != first]
        return f"{p.name}={'|'.join([first, *rest])}"
    return f"{p.name}={_default_text(p.default, node)}"


def sig_line(spec: OpSpec) -> str:
    """One signature line within SIG_MAX_TOKENS (40 tokens of render.estimate_tokens, i.e. at most 140 characters;
    section 9), e.g. 'measure.thickness(model, of=material|gap, method=ray|sphere|layer, limit_mm=0.8, region=None,
    voxel_mm=None, ...) -> min_mm p05_mm [stable]'. Defaults that come from the configuration (printer, material)
    show as "=default"; when the line is too long the trailing parameters are replaced by "...", then trailing
    return keys are dropped."""
    params, _ = _typed_params(spec)
    config_defaults = _config_default_names()
    texts = [_param_text(p, config_defaults) for p in params] if params is not None else ["..."]
    keys = [k for k, m in spec.returns.items() if m.priority == 0] or list(spec.returns)
    if spec.name.split(".")[0] == "check":
        keys = ["verdict", *keys]
    tail = f" [{spec.stability}]"
    limit = min(SIG_MAX_CHARS, SIG_BUDGET_CHARS)
    while True:
        returns = " ".join(keys)
        line = f"{spec.name}({', '.join(texts)})" + (f" -> {returns}" if returns else "") + tail
        if len(line) <= limit:
            return line
        if len(texts) > 1 and (texts[-1] != "..." or len(texts) > 2):
            if texts[-1] == "...":
                texts.pop(-2)
            else:
                texts[-1] = "..."
            continue
        if len(keys) > 1:
            keys.pop()
            continue
        return line[: limit - 3] + "..."


def _config_default_names() -> frozenset[str]:
    try:
        from cad_for_ai.core.config import Settings

        return frozenset(Settings().defaults)
    except (ImportError, AttributeError, TypeError):
        return frozenset({"printer", "material"})
