"""References and selectors (section 4.9): parsers for the model-ref, entity-ref and selector grammar.

The tokenizer tracks parenthesis and bracket depth: inside "[" "]" only brackets are significant, so "+ - , ^ ~ ."
inside a KEY belong to the KEY; "+" and "-" are selector operators only at depth 0; "::" splits the model part at
its first depth-0 occurrence; "~~" is read before "~". Syntax errors raise E_REF_SYNTAX with the 1-based column in
the message ("at col 7") and as the `column` attribute of the raised CadError.

Parsing never touches the filesystem or a workspace: resolution (names, versions, kinds, raw-index staleness) is
done by the workspace and kernel.select. A word matching [a-z]INT ("e3") parses as an entity id; kernel.select reads
it as a tag on models other than sketches and flats.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal

from cad_for_ai.core.errors import REF_SYNTAX_FIX, CadError

__all__ = [
    "FACE_TYPES",
    "GEOMETRIC_KINDS",
    "KINDS",
    "MAX_NESTING",
    "MODEL_EXTENSIONS",
    "EntityRefAst",
    "FilterAst",
    "ModelRefAst",
    "SelectorAst",
    "TermAst",
    "brief_selector",
    "format_name",
    "is_file_ref",
    "parse_entity_ref",
    "parse_entity_value",
    "parse_model_ref",
    "parse_selector",
    "split_model",
]


@dataclass(frozen=True)
class ModelRefAst:
    """A parsed model_ref: a workspace name (with version), a file, a fixture, a pipeline step or a result."""

    kind: Literal["name", "file", "fixture", "step", "result"]
    value: str  # name, path, fixture name, step id or result hex
    version: str | None = None  # "v3", "3f9a1c2e", "latest"
    path: str | None = None  # ".models.out" part of r:ID.PATH / $STEP.PATH, without the leading "."
    params: Mapping[str, str] | None = None  # fixture:tube:od_mm=20,id_mm=16 -> {"od_mm": "20", "id_mm": "16"}


@dataclass(frozen=True)
class FilterAst:
    """One filter of KIND(...): name is all type normal axis parallel perp r d area length x y z near max min in
    of tag name layer convex concave nth tol."""

    name: str
    op: Literal["=", "<", ">", "<=", ">="] | None = None  # comparison of numeric filters; "=" for key=value
    value: Any = None  # types tuple, direction token or vector, number, point, ("box", 6 numbers), axis letter, word
    tol: float | None = None  # "+-" NUM of numeric filters, "~" NUM (deg) of direction filters


@dataclass(frozen=True)
class TermAst:
    """One selector term: all, a generated name (EREF), an entity id, a tag, KIND(filters), a raw index, a point,
    axis(...), plane(...), plane:z=5, xy/yz/xz, or a parenthesised selector."""

    kind: Literal["all", "eref", "entity_id", "tag", "kind", "raw", "point", "axis", "plane", "group"]
    value: Any = None  # eref: sorted operand names; entity_id: "e3"; tag; KIND word; raw: (SKIND, index, hash8);
    # point: (x, y, z); plane: ("z", 5.0) for plane:z=5 or "xy" / "yz" / "xz"
    filters: tuple[FilterAst, ...] = ()  # kind terms
    free: bool = False  # eref ending in "^free"
    k: int | None = None  # eref "~~k"
    sub: SelectorAst | None = None  # axis(...), plane(...) and "(" selector ")"


@dataclass(frozen=True)
class SelectorAst:
    """A parsed selector: terms combined left to right by "+" (union) and "-" (difference)."""

    terms: tuple[TermAst, ...]
    ops: tuple[Literal["+", "-"], ...] = ()  # len(terms) - 1 operators
    text: str = ""  # the source text


@dataclass(frozen=True)
class EntityRefAst:
    """A parsed entity_ref: optional model part ("model::"), optional QUAL (assembly part or flat layer), selector."""

    model: ModelRefAst | None
    qual: str | None
    selector: SelectorAst


KINDS: frozenset[str] = frozenset(
    {"face", "faces", "edge", "edges", "vertex", "vertices", "body", "bodies", "part", "parts", "entity", "entities"}
)
SKINDS: frozenset[str] = frozenset({"face", "edge", "vertex", "body"})
FACE_TYPES: tuple[str, ...] = ("plane", "cyl", "cone", "sphere", "torus", "bspline", "other")
EDGE_TYPES: tuple[str, ...] = ("line", "circle", "arc", "ellipse", "bspline", "polyline", "other")
_FACE_KINDS = frozenset({"face", "faces"})
_EDGE_KINDS = frozenset({"edge", "edges", "entity", "entities"})
_DIR_TOKENS = ("+x", "-x", "+y", "-y", "+z", "-z")
_FILTER_NAMES = (
    "all",
    "type",
    "normal",
    "axis",
    "parallel",
    "perp",
    "r",
    "d",
    "area",
    "length",
    "x",
    "y",
    "z",
    "near",
    "max",
    "min",
    "in",
    "of",
    "tag",
    "name",
    "layer",
    "convex",
    "concave",
    "nth",
    "tol",
)
# Model file extensions recognised without a "/" or "file:" prefix (section 4.9: "ends in a registered extension");
# readers registered by WP-io and plugins are added from the extension store at parse time.
MODEL_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".stl",
        ".3mf",
        ".obj",
        ".ply",
        ".off",
        ".xyz",
        ".pts",
        ".step",
        ".stp",
        ".iges",
        ".igs",
        ".brep",
        ".brp",
        ".dxf",
        ".svg",
        ".gltf",
        ".glb",
        ".scad",
        ".gcode",
        ".gco",
        ".bgcode",
    }
)

MAX_NESTING = 100  # "(" / axis( / plane( levels of a selector: the parser recurses once per level

_NAME_RE = re.compile(r"[a-z][a-z0-9_-]{0,63}")
_IDENT_RE = re.compile(r"[a-z][a-z0-9_]*")
_PART_RE = re.compile(r"[a-z][a-z0-9_]*")
_LAYER_RE = re.compile(r"[A-Z][A-Za-z0-9_]*")
_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUM_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_INT_RE = re.compile(r"\d+")
_HEX_RE = re.compile(r"[0-9a-f]{8,64}")
_VERSION_RE = re.compile(r"(?:v\d+|[0-9a-f]{8,64}|latest)")
_PATH_RE = re.compile(r"[A-Za-z0-9_]+(?:\[\d+\])*(?:\.[A-Za-z0-9_]+(?:\[\d+\])*)*")
_DRIVE_RE = re.compile(r"[A-Za-z]:[/\\]")
_ENTITY_ID_RE = re.compile(r"[a-z]\d+")
_KV_KEY_RE = re.compile(r"[a-z][a-z0-9_]*")


def _error(text: str, pos: int, what: str) -> CadError:
    col = pos + 1
    shown = text if len(text) <= 80 else text[:77] + "..."
    err = CadError("E_REF_SYNTAX", f"{what} at col {col} in {shown!r}", REF_SYNTAX_FIX)
    err.column = col  # type: ignore[attr-defined]
    return err


def _registered_extensions() -> set[str]:
    from cad_for_ai.core.extensions import extension_records

    return {key for kind, key, _ in extension_records() if kind in ("reader", "writer") and key.startswith(".")}


def is_file_ref(s: str) -> bool:
    """True when `s` is read as a file by the model_ref grammar: a drive path, "file:", a "/" or "\\", or a name
    ending in a registered model file extension."""
    if _DRIVE_RE.match(s) or s.startswith("file:") or "/" in s or "\\" in s:
        return True
    dot = s.rfind(".")
    if dot <= 0:
        return False
    ext = s[dot:].lower()
    return ext in MODEL_EXTENSIONS or ext in _registered_extensions()


def parse_model_ref(s: str) -> ModelRefAst:
    """Parse a model_ref: drive paths first (C:/x.stl, r:\\x.step are files), fixture:, r:HEX, $STEP, file: or
    paths (containing / or \\ or a registered extension), NAME[@VERSION]; E_REF_SYNTAX with the column."""
    return _model_ref(s, s, 0)


def _model_ref(full: str, s: str, base: int) -> ModelRefAst:
    if not isinstance(s, str):
        raise _error(str(s), 0, f"expected a reference string, got {type(s).__name__}")
    if not s or s != s.strip():
        pos = 0 if not s or s[0].isspace() else len(s.rstrip())
        raise _error(full, base + pos, "empty reference" if not s.strip() else "blank space in a reference")
    if _DRIVE_RE.match(s):
        return ModelRefAst("file", s.replace("\\", "/"))
    if s.startswith("fixture:"):
        return _fixture_ref(full, s, base)
    if s.startswith("r:"):
        match = _HEX_RE.match(s, 2)
        if match is None:
            raise _error(full, base + 2, "expected 8 to 64 lowercase hex digits after 'r:'")
        end = match.end()
        path = None
        if end < len(s):
            if s[end] != ".":
                raise _error(full, base + end, "expected '.' and a path after the result id")
            pmatch = _PATH_RE.fullmatch(s, end + 1)
            if pmatch is None:
                raise _error(full, base + end + 1, "expected a dotted path such as models.out")
            path = s[end + 1 :]
        return ModelRefAst("result", match.group(0), path=path)
    if s.startswith("$"):
        match = re.compile(r"[a-z][a-z0-9_]*(?:@\d+)?").match(s, 1)
        if match is None:
            raise _error(full, base + 1, "expected a step id after '$'")
        end = match.end()
        path = None
        if end < len(s):
            if s[end] != ".":
                raise _error(full, base + end, "expected '.' and a path after the step id")
            if _PATH_RE.fullmatch(s, end + 1) is None:
                raise _error(full, base + end + 1, "expected a dotted path such as models.out")
            path = s[end + 1 :]
        return ModelRefAst("step", match.group(0), path=path)
    if s.startswith("file:"):
        if len(s) == 5:
            raise _error(full, base + 5, "expected a path after 'file:'")
        return ModelRefAst("file", s[5:].replace("\\", "/"))
    if is_file_ref(s):
        return ModelRefAst("file", s.replace("\\", "/"))
    match = _NAME_RE.match(s)
    if match is None:
        raise _error(full, base, "expected a model name ([a-z][a-z0-9_-]*), a file, fixture:, r:ID or $step")
    end = match.end()
    if end == len(s):
        return ModelRefAst("name", s)
    if s[end] == "@":
        version = s[end + 1 :]
        if not _VERSION_RE.fullmatch(version):
            raise _error(full, base + end + 1, "expected a version: v<N>, 8-64 hex digits or latest")
        return ModelRefAst("name", s[:end], version=version)
    if s[end] == "." and len(s) - end <= 8:
        raise _error(full, base + end, f"unknown file extension {s[end:]!r} (write file:{s} or ./{s})")
    raise _error(full, base + end, f"unexpected {s[end]!r} in a model name (names have no '.', ':' or spaces)")


def _fixture_ref(full: str, s: str, base: int) -> ModelRefAst:
    pos = len("fixture:")
    match = _IDENT_RE.match(s, pos)
    if match is None:
        raise _error(full, base + pos, "expected a fixture name after 'fixture:'")
    name = match.group(0)
    pos = match.end()
    if pos == len(s):
        return ModelRefAst("fixture", name, params=MappingProxyType({}))
    if s[pos] != ":":
        raise _error(full, base + pos, "expected ':' before fixture parameters")
    params: dict[str, str] = {}
    pos += 1
    while True:
        kmatch = _KV_KEY_RE.match(s, pos)
        if kmatch is None:
            raise _error(full, base + pos, "expected a parameter name (k=v)")
        key = kmatch.group(0)
        pos = kmatch.end()
        if pos >= len(s) or s[pos] != "=":
            raise _error(full, base + pos, "expected '=' after the parameter name")
        pos += 1
        end = s.find(",", pos)
        end = len(s) if end < 0 else end
        value = s[pos:end]
        if not value or any(c.isspace() for c in value):
            raise _error(full, base + pos, f"expected a value for {key}")
        if "=" in value:  # "x_mm=15:y_mm=5": the parameters are separated by ":" instead of ","
            sep = max(value.rfind(":", 0, value.index("=")), value.rfind(";", 0, value.index("=")))
            at = pos + (sep if sep >= 0 else value.index("="))
            raise _error(full, base + at, "expected ',' between fixture parameters (fixture:<name>:k=v,k=v)")
        if key in params:
            raise _error(full, base + kmatch.start(), f"parameter {key} given twice")
        params[key] = value
        pos = end
        if pos == len(s):
            break
        pos += 1
    return ModelRefAst("fixture", name, params=MappingProxyType(params))


def split_model(s: str) -> tuple[str | None, str, int]:
    """Split "model::rest" at the first depth-0 "::": (model part or None, rest, offset of rest in `s`)."""
    depth = 0
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif c == ":" and depth == 0 and s.startswith("::", i):
            return s[:i], s[i + 2 :], i + 2
        i += 1
    return None, s, 0


def parse_entity_ref(s: str) -> EntityRefAst:
    """Parse [model_ref "::"] [QUAL "/"] selector; E_REF_SYNTAX with the column."""
    if not isinstance(s, str) or not s.strip():
        raise _error(str(s), 0, "empty reference")
    model_text, rest, offset = split_model(s)
    model = None
    if model_text is not None:
        if not model_text:
            raise _error(s, 0, "expected a model before '::'")
        model = _model_ref(s, model_text, 0)
    if not rest:
        raise _error(s, offset, "expected a selector after '::'")
    qual = None
    slash = _depth0_find(rest, "/")
    if slash >= 0:
        qual = rest[:slash]
        if not (_PART_RE.fullmatch(qual) or _LAYER_RE.fullmatch(qual)):
            raise _error(s, offset, "expected an assembly part ([a-z][a-z0-9_]*) or a layer ([A-Z][A-Za-z0-9_]*)")
        rest = rest[slash + 1 :]
        offset += slash + 1
        if not rest:
            raise _error(s, offset, "expected a selector after '/'")
    selector = _SelectorParser(s, offset, len(rest)).parse()
    return EntityRefAst(model=model, qual=qual, selector=selector)


def parse_entity_value(s: str, *, has_model: bool, kinds: Sequence[str] | None = None) -> EntityRefAst:
    """An entity parameter by the bare-word rule of 4.9: with a `model` parameter a value without "::" is a selector
    on that model; without one it is a model ref (the whole model, selector `all`); "name::selector" selects.

    Planes, points and axes are constructs, never whole models: a parameter whose Ref kinds are only plane, point
    or axis (PlaneSpec) always reads a selector ("xy", "plane:z=5", "plane(plate.end)"), and on any op a value that
    is no model ref but a selector of model-free terms only ("plane:z=5", "point(1,2,3)") is that selector."""
    if not isinstance(s, str) or not s.strip():
        raise _error(str(s), 0, "empty reference")
    model_text, _, _ = split_model(s)
    if model_text is not None or has_model:
        return parse_entity_ref(s)
    if kinds is not None and kinds and set(kinds) <= GEOMETRIC_KINDS:
        return parse_entity_ref(s)
    try:
        model = parse_model_ref(s)
    except CadError as model_error:
        try:
            parsed = parse_entity_ref(s)
        except CadError:
            raise model_error from None
        if not _model_free(parsed.selector):
            raise model_error from None
        return parsed
    return EntityRefAst(model=model, qual=None, selector=SelectorAst((TermAst("all"),), (), "all"))


# Entity kinds that are geometric constructs rather than parts of a model (4.2 PlaneSpec, 4.9 point/axis/plane).
GEOMETRIC_KINDS: frozenset[str] = frozenset({"plane", "point", "axis"})


def _model_free(sel: SelectorAst) -> bool:
    """True when every term needs no model: plane:<axis>=NUM, xy / yz / xz, point(x,y,z) (or groups of them)."""
    for t in sel.terms:
        if t.kind == "group" and t.sub is not None:
            if not _model_free(t.sub):
                return False
        elif not (t.kind == "point" or (t.kind == "plane" and t.value is not None)):
            return False
    return True


def parse_selector(s: str) -> SelectorAst:
    """Parse a selector (bracket-aware tokenizer); E_REF_SYNTAX with the column."""
    if not isinstance(s, str) or not s.strip():
        raise _error(str(s), 0, "empty selector")
    return _SelectorParser(s, 0, len(s)).parse()


def format_name(parts: Sequence[str], *, free: bool = False, k: int | None = None) -> str:
    """The sorted EREF: operands sorted byte-wise and joined with "^", then "^free", then "~~k"."""
    if not parts:
        raise ValueError("format_name needs at least one face name")
    text = "^".join(sorted(parts, key=lambda p: p.encode("utf-8")))
    if free:
        text += "^free"
    if k is not None:
        text += f"~~{int(k)}"
    return text


def brief_selector(text: str, limit: int = 100) -> str:
    """A stored selector as a reply shows it: a long sum of names with the first ones and how many there are."""
    if len(text) <= limit:
        return text
    depth, ends = 0, []  # where the names end
    for i, c in enumerate(text):
        depth += (c in "([") - (c in ")]")
        if c == "+" and depth == 0:
            ends.append(i)
    shown = max((end for end in ends if end <= limit), default=0)
    if not shown:
        return f"{text[:limit]}..."
    return f"{text[:shown]}+... ({len(ends) + 1} in all)"


def _depth0_find(s: str, ch: str) -> int:
    depth = 0
    for i, c in enumerate(s):
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif c == ch and depth == 0:
            return i
    return -1


class _SelectorParser:
    """Recursive descent over s[start:start+length]; positions are indexes into the full reference text."""

    def __init__(self, full: str, start: int, length: int) -> None:
        self.s = full
        self.i = start
        self.end = start + length
        self.depth = 0

    def nested(self) -> SelectorAst:
        """A parenthesised sub-selector, at most MAX_NESTING levels deep (E_REF_SYNTAX beyond)."""
        if self.depth >= MAX_NESTING:
            raise self.err(f"selectors nest at most {MAX_NESTING} levels deep")
        self.depth += 1
        try:
            return self.selector()
        finally:
            self.depth -= 1

    # -- helpers -------------------------------------------------------------------------------------------------
    def err(self, what: str, pos: int | None = None) -> CadError:
        return _error(self.s, self.i if pos is None else pos, what)

    def peek(self, k: int = 0) -> str:
        j = self.i + k
        return self.s[j] if j < self.end else ""

    def skip_ws(self) -> None:
        while self.i < self.end and self.s[self.i] in " \t":
            self.i += 1

    def expect(self, ch: str) -> None:
        self.skip_ws()
        if self.peek() != ch:
            found = repr(self.peek()) if self.peek() else "the end"
            raise self.err(f"expected {ch!r}, found {found}")
        self.i += 1

    def match(self, regex: re.Pattern[str]) -> str | None:
        m = regex.match(self.s, self.i, self.end)
        if m is None or m.end() == m.start():
            return None
        self.i = m.end()
        return m.group(0)

    def number(self, what: str = "a number") -> float:
        self.skip_ws()
        text = self.match(_NUM_RE)
        if text is None:
            raise self.err(f"expected {what}")
        return float(text)

    def integer(self, what: str = "an integer") -> int:
        text = self.match(_INT_RE)
        if text is None:
            raise self.err(f"expected {what}")
        return int(text)

    def word_ahead(self) -> tuple[str, int]:
        m = _WORD_RE.match(self.s, self.i, self.end)
        return (m.group(0), m.end()) if m else ("", self.i)

    # -- grammar -------------------------------------------------------------------------------------------------
    def parse(self) -> SelectorAst:
        sel = self.selector()
        self.skip_ws()
        if self.i < self.end:
            raise self.err(f"unexpected {self.peek()!r} (expected '+', '-' or the end)")
        return sel

    def selector(self) -> SelectorAst:
        self.skip_ws()
        start = self.i
        terms = [self.term()]
        ops: list[Literal["+", "-"]] = []
        while True:
            self.skip_ws()
            c = self.peek()
            if c not in ("+", "-"):
                break
            self.i += 1
            ops.append("+" if c == "+" else "-")
            terms.append(self.term())
        return SelectorAst(tuple(terms), tuple(ops), self.s[start : self.i].strip())

    def term(self) -> TermAst:
        self.skip_ws()
        c = self.peek()
        if c == "(":
            self.i += 1
            sub = self.nested()
            self.expect(")")
            return TermAst("group", sub=sub)
        if not c:
            raise self.err("expected a selector term")
        if not (c.isalpha() or c == "_"):
            raise self.err(f"unexpected {c!r} (expected a name, tag, kind(...) or '(')")
        word, after = self.word_ahead()
        nxt = self.s[after] if after < self.end else ""
        if word in KINDS and nxt == "(":
            self.i = after
            return self.kind_term(word)
        if word in SKINDS and nxt == ":":
            self.i = after
            return self.raw_term(word)
        if word == "point" and nxt == "(":
            self.i = after + 1
            x = self.number("x")
            self.expect(",")
            y = self.number("y")
            self.expect(",")
            z = self.number("z")
            self.expect(")")
            return TermAst("point", value=(x, y, z))
        if word in ("axis", "plane") and nxt == "(":
            self.i = after + 1
            sub = self.nested()
            self.expect(")")
            return TermAst("axis" if word == "axis" else "plane", sub=sub)
        if word == "plane" and nxt == ":":
            self.i = after + 1
            axis = self.match(re.compile(r"[xyz]"))
            if axis is None:
                raise self.err("expected x, y or z after 'plane:'")
            if self.peek() != "=":
                raise self.err("expected '=' after the plane axis")
            self.i += 1
            value = self.number("the plane offset in mm")
            return TermAst("plane", value=(axis, value))
        if nxt in (".", "["):
            return self.eref()
        if not _IDENT_RE.fullmatch(word):
            raise self.err(f"unexpected {word!r}: tags and names are lowercase ([a-z][a-z0-9_]*)")
        self.i = after
        if word == "all":
            return TermAst("all")
        if word in ("xy", "yz", "xz"):
            return TermAst("plane", value=word)
        if _ENTITY_ID_RE.fullmatch(word):
            return TermAst("entity_id", value=word)
        return TermAst("tag", value=word)

    def raw_term(self, skind: str) -> TermAst:
        self.i += 1  # ":"
        index = self.integer("the raw index after ':'")
        if self.peek() != "@":
            raise self.err("expected '@' and the 8-hex version hash after the raw index")
        self.i += 1
        digest = self.match(_HEX_RE)
        if digest is None:
            raise self.err("expected the version hash (8 to 64 lowercase hex digits)")
        return TermAst("raw", value=(skind, index, digest))

    def ename(self) -> str:
        start = self.i
        feature = self.match(_IDENT_RE)
        if feature is None:
            raise self.err("expected a feature name ([a-z][a-z0-9_]*)")
        if self.peek() != ".":
            raise self.err("expected '.' and a role after the feature")
        self.i += 1
        role = self.match(_IDENT_RE)
        if role is None:
            raise self.err("expected a role ([a-z][a-z0-9_]*) after '.'")
        if self.peek() == "[":
            self.key()
        if self.peek() == "~" and self.peek(1) != "~":
            self.i += 1
            if self.integer("the split index after '~'") < 1:
                raise self.err("split indexes start at 1", self.i - 1)
        if self.peek() == ".":
            raise self.err("a name has one '.' (feature.role[key]); use feature::... for models")
        return self.s[start : self.i]

    def key(self) -> None:
        open_at = self.i
        depth = 0
        while self.i < self.end:
            c = self.s[self.i]
            if c == "[":
                depth += 1
            elif c == "]":
                depth -= 1
                if depth == 0:
                    if self.i == open_at + 1:
                        raise self.err("empty key '[]'", open_at)
                    self.i += 1
                    return
            self.i += 1
        raise self.err("unbalanced '[' in the key", open_at)

    def eref(self) -> TermAst:
        names = [self.ename()]
        free = False
        while self.peek() == "^":
            self.i += 1
            word, after = self.word_ahead()
            if word == "free" and (after >= self.end or self.s[after] not in ".["):
                self.i = after
                free = True
                break
            names.append(self.ename())
        k = None
        if self.peek() == "~" and self.peek(1) == "~":
            self.i += 2
            k = self.integer("the index after '~~'")
            if k < 1:
                raise self.err("'~~' indexes start at 1", self.i - 1)
        if free and len(names) != 1:
            raise self.err("'^free' follows exactly one face name")
        if len(names) > 3:
            raise self.err("a name joins at most 3 faces (face, edge, vertex)")
        ordered = tuple(sorted(names, key=lambda n: n.encode("utf-8")))
        return TermAst("eref", value=ordered, free=free, k=k)

    def kind_term(self, kind: str) -> TermAst:
        self.i += 1  # "("
        self.skip_ws()
        filters: list[FilterAst] = []
        if self.peek() == ")":
            self.i += 1
            return TermAst("kind", value=kind)
        while True:
            filters.append(self.filter(kind))
            self.skip_ws()
            c = self.peek()
            if c == ",":
                self.i += 1
                continue
            if c == ")":
                self.i += 1
                break
            raise self.err(f"expected ',' or ')' in {kind}(...)" + ("" if c else ", found the end"))
        return TermAst("kind", value=kind, filters=tuple(filters))

    def filter(self, kind: str) -> FilterAst:
        self.skip_ws()
        start = self.i
        name = self.match(re.compile(r"[a-z]+"))
        if name is None:
            raise self.err("expected a filter such as type=cyl, r<3, near=(0,0,5)")
        c = self.peek()
        if name in ("all", "convex", "concave") and c != "=":
            return FilterAst(name)
        if name == "type":
            self.expect_eq(name)
            allowed = FACE_TYPES if kind in _FACE_KINDS else EDGE_TYPES if kind in _EDGE_KINDS else None
            types = [self.type_name(allowed)]
            while self.peek() == "|":
                self.i += 1
                types.append(self.type_name(allowed))
            return FilterAst("type", "=", tuple(types))
        if name in ("normal", "axis", "parallel", "perp"):
            self.expect_eq(name)
            direction = self.direction(allow_letter=name != "normal")
            tol = None
            if self.peek() == "~":
                self.i += 1
                tol = self.number("the angle tolerance in deg")
            return FilterAst(name, "=", direction, tol)
        if name in ("r", "d", "area", "length", "x", "y", "z"):
            self.skip_ws()
            op = self.match(re.compile(r"<=|>=|=|<|>"))
            if op is None:
                raise self.err(f"expected =, <, >, <= or >= after {name}")
            value = self.number()
            tol = None
            self.skip_ws()
            if self.s.startswith("+-", self.i):
                self.i += 2
                tol = self.number("the tolerance after '+-'")
            return FilterAst(name, op, value, tol)  # type: ignore[arg-type]
        if name == "near":
            self.expect_eq(name)
            self.expect("(")
            point = (self.number("x"), self.comma_number("y"), self.comma_number("z"))
            self.expect(")")
            return FilterAst("near", "=", point)
        if name in ("max", "min"):
            self.expect_eq(name)
            axis = self.match(re.compile(r"[xyz]"))
            if axis is None:
                raise self.err(f"expected x, y or z after {name}=")
            return FilterAst(name, "=", axis)
        if name == "in":
            self.expect_eq(name)
            shape = self.match(re.compile(r"box|sphere"))
            if shape is None:
                raise self.err("expected box(...) or sphere(...) after in=")
            count = 6 if shape == "box" else 4
            self.expect("(")
            nums = [self.number()]
            for _ in range(count - 1):
                nums.append(self.comma_number())
            self.expect(")")
            return FilterAst("in", "=", (shape, tuple(nums)))
        if name in ("of", "tag", "name"):
            self.expect_eq(name)
            word = self.match(_IDENT_RE)
            if word is None:
                raise self.err(f"expected a lowercase name ([a-z][a-z0-9_]*) after {name}=")
            return FilterAst(name, "=", word)
        if name == "layer":
            self.expect_eq(name)
            word = self.match(_LAYER_RE)
            if word is None:
                raise self.err("expected a layer name ([A-Z][A-Za-z0-9_]*) after layer=")
            return FilterAst(name, "=", word)
        if name == "nth":
            self.expect_eq(name)
            return FilterAst("nth", "=", self.integer("an integer after nth="))
        if name == "tol":
            self.expect_eq(name)
            return FilterAst("tol", "=", self.number("the tolerance in mm after tol="))
        raise self.err(f"unknown filter {name!r} (filters: {', '.join(_FILTER_NAMES)})", start)

    def expect_eq(self, name: str) -> None:
        self.skip_ws()
        if self.peek() != "=":
            raise self.err(f"expected '=' after {name}")
        self.i += 1
        self.skip_ws()

    def comma_number(self, what: str = "a number") -> float:
        self.expect(",")
        return self.number(what)

    def type_name(self, allowed: tuple[str, ...] | None) -> str:
        start = self.i
        word = self.match(re.compile(r"[a-z]+"))
        if word is None:
            raise self.err("expected a type name")
        valid = allowed if allowed is not None else (*FACE_TYPES, *EDGE_TYPES)
        if word not in valid:
            raise self.err(f"unknown type {word!r} (allowed: {' '.join(valid)})", start)
        return word

    def direction(self, *, allow_letter: bool) -> str | tuple[float, float, float]:
        c = self.peek()
        if c in ("+", "-") and self.peek(1) in ("x", "y", "z"):
            self.i += 2
            return c + self.s[self.i - 1]
        if c in ("x", "y", "z") and not (self.peek(1).isalnum() or self.peek(1) == "_"):
            if not allow_letter:
                raise self.err("normal= needs a signed direction (+x -x +y -y +z -z) or [x,y,z]")
            self.i += 1
            return c
        if c == "[":
            self.i += 1
            x = self.number("x")
            y = self.comma_number("y")
            z = self.comma_number("z")
            self.expect("]")
            if x == 0 and y == 0 and z == 0:
                raise self.err("the direction [0,0,0] has no length")
            return (x, y, z)
        raise self.err("expected a direction: +x -x +y -y +z -z, x y z, or [x,y,z]")
