"""The expression language (section 4.14) for assertions, `calc.expr`, intents and rule packs.

Parsed with ast.parse(mode="eval") after a pre-tokenizer that reads the units of literals ("0.35mm", "2 deg",
"1.5kN", "20MPa"). Allowed: and or not, unary - +, + - * / // % ** (|exponent| <= 64), comparisons incl. chained,
in / not in; numbers, strings, True False None, lists and tuples; attribute paths and subscripts; calls of
FUNCTIONS only and the constant pi. Names resolve in order: vars.<x> and item.<x>; steps.<id>.<path> and
baseline.<id>.<path>; envelope paths data checks verdict findings models files (and ok, error, warn, summary, so
regression cases can assert on error envelopes); a variable given directly in the environment; a bare metric name
as data.<name>. Dunder access, lambdas, comprehensions and other calls raise E_EXPR_INVALID. There is no eval
anywhere: the checked tree is interpreted node by node.

Units (core.quantity): a literal is converted into the unit of the name it is added to or compared with (l10_h >=
2000h), a number without a unit counts in that unit, and values of different kinds are refused. A result is a plain
number: in the unit its names count in, in the standard unit when only literals gave one, or in the `unit` the caller
asks for. A power after one unit belongs to the formula (5mm**2 is (5 mm)^2 = 25 mm2; 5mm2 is 5 mm2), after a compound
unit to its last part (N/mm**2). Numbers in quotes are numbers ("50", "10 mm"); other text can be compared with ==, !=
and in, but not ordered or used in arithmetic. A comma in a number would make a list of a limit (l10_h >= 20,000h),
which is always true: such a formula is refused.

Evaluation stays O(nodes) because results are bounded, not only exponents: integers from ** and * stay within
MAX_INT_BITS bits, repetitions within MAX_SEQUENCE items (nested items counted), round() takes |ndigits| <=
MAX_ROUND_DIGITS, and '%' never formats strings; each excess raises E_EXPR_INVALID.
"""

from __future__ import annotations

import ast
import contextlib
import dataclasses
import difflib
import keyword
import math
import operator
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from cad_for_ai.core import quantity, units
from cad_for_ai.core.endings import ending
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.quantity import Ending, KindError, Quantity, StepError, Trust, UnitError

__all__ = [
    "CONSTANTS",
    "ENVELOPE_ROOTS",
    "FUNCTIONS",
    "MAX_DEPTH",
    "MAX_EXPONENT",
    "MAX_INT_BITS",
    "MAX_NODES",
    "MAX_ROUND_DIGITS",
    "MAX_SEQUENCE",
    "Expr",
    "compile_expr",
    "evaluate",
    "evaluate_with_unit",
    "explain",
    "judge",
    "names",
    "reads",
]

FUNCTIONS: tuple[str, ...] = (
    "abs",
    "min",
    "max",
    "len",
    "round",
    "sum",
    "all",
    "any",
    "sqrt",
    "within",
    "sin",
    "cos",
    "tan",
    "radians",
    "degrees",
    "exp",
    "log",
)
# Fewest and most values of a function (0: any number of them); one for all others
_ARGUMENTS = {"round": (1, 2), "sum": (1, 2), "log": (1, 2), "within": (3, 3), "min": (1, 0), "max": (1, 0)}
CONSTANTS: tuple[str, ...] = ("pi",)
MAX_NODES = 1000
MAX_DEPTH = 100  # nesting levels of the tree: evaluation recurses once per level
MAX_EXPONENT = 64
MAX_SEQUENCE = 10_000  # most items (nested items counted, string characters) a repetition may build
MAX_INT_BITS = 4096  # largest integer ** and * may build: results are bounded, so evaluation stays O(nodes)
MAX_ROUND_DIGITS = 308  # |ndigits| of round(): round(1, -10**9) would build 10**(10**9)
# Root names, in resolution order (4.14), plus the envelope keys regression cases assert on.
PIPELINE_ROOTS: tuple[str, ...] = ("vars", "item", "steps", "baseline")
ENVELOPE_ROOTS: tuple[str, ...] = (
    "data",
    "checks",
    "verdict",
    "findings",
    "models",
    "files",
    "ok",
    "error",
    "warn",
    "summary",
)

_FIX = (
    "use arithmetic, comparisons, and/or/not, in, the functions abs min max len round sum all any sqrt within sin "
    "cos tan radians degrees exp log, pi, and the names of the call"
)
_ALLOWED_NODES: tuple[type, ...] = (
    ast.Expression,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.UnaryOp,
    ast.Not,
    ast.USub,
    ast.UAdd,
    ast.BinOp,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
    ast.Compare,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.NotIn,
    ast.Constant,
    ast.List,
    ast.Tuple,
    ast.Name,
    ast.Attribute,
    ast.Subscript,
    ast.Slice,
    ast.Call,
    ast.Load,
)
_NUMBER_RE = re.compile(r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
# One word of a unit, also with the signs that parameters accept (deg, micro, squared, cubed): mm, mm2, mm^2
_WORD_RE = re.compile(r"[A-Za-z\u00b0\u00b5\u03bc][A-Za-z0-9_\u00b0\u00b5\u03bc\u00b2\u00b3]*(?:\^\d+)?")
_POWER_RE = re.compile(r"\s*\*\*\s*(\d+)(?![\w.])")
_INCH_RE = re.compile(r"([\d.]+) +in\b")
_PERCENT_RE = re.compile(r"([\d.]+) *%")
_COMMA_RE = re.compile(r"(?<![\d.,])\d+(?:,\d+)+")
_KEYWORDS = frozenset(keyword.kwlist)
_NOISE = 1e-14  # what doubles leave of a difference of equal numbers, relative to them
_MAX_WORDS = 6  # words of one unit: W/m/K, kg*m**2/s**2
_FIX_UNITS = "compare and add values of one kind; give every number its unit (1.24g/cm3) or none of them"
_FIX_SUM = "for a weighted sum of plain numbers give one part a factor: mass_g + 1*sag_mm"
_FIX_WORD = "use a unit listed by meta.units, and an operator between a number and a name"
_FIX_TEXT = "give the number without quotes, or as a text with its unit such as '10 mm'"


@dataclass(frozen=True)
class Expr:
    """A validated expression: the source, the text with each unit literal as a number in the standard unit of its
    kind, and its checked AST."""

    src: str
    text: str
    tree: ast.Expression
    nodes: int
    cols: tuple[int, ...] = ()  # for each character of `text`, its 0-based column in `src`
    ends: tuple[int, ...] = ()  # and the column after it, which is behind the unit of a literal
    literals: Mapping[tuple[int, int], Quantity] = field(default_factory=dict, hash=False)  # by (line, byte column)
    words: frozenset[str] = frozenset()  # the words used as units


def _invalid(msg: str, src: str, col: int | None, fix: str = _FIX) -> CadError:
    where = f" at col {col + 1}" if col is not None else ""
    shown = src if len(src) <= 80 else src[:77] + "..."
    err = CadError("E_EXPR_INVALID", f"{msg}{where} in {shown!r}", fix)
    err.column = None if col is None else col + 1  # type: ignore[attr-defined]
    return err


@dataclass
class _Tokens:
    """The text for the parser, built piece by piece with its way back to the source."""

    text: list[str] = field(default_factory=list)
    cols: list[int] = field(default_factory=list)
    ends: list[int] = field(default_factory=list)
    literals: dict[tuple[int, int], Quantity] = field(default_factory=dict)
    words: set[str] = field(default_factory=set)
    line: int = 1
    column: int = 0  # in bytes, as the parser counts

    def copy(self, src: str, i: int, j: int) -> None:
        for k in range(i, j):
            self.add(src[k], k, k + 1)

    def add(self, piece: str, start: int, end: int) -> None:
        self.text.append(piece)
        self.cols.extend([start] * len(piece))
        self.ends.extend([end] * len(piece))
        if piece == "\n":
            self.line, self.column = self.line + 1, 0
        else:
            self.column += len(piece.encode("utf-8"))

    def add_literal(self, value: Quantity, start: int, end: int) -> None:
        number = value.number
        if number < 0:  # 0F is -17.8 degC: in brackets, so that a power or a minus before it stays right
            self.add("(", start, start)
        self.literals[(self.line, self.column)] = value
        self.add(repr(number), start, end)
        if number < 0:
            self.add(")", end, end)


def _read_units(src: str, names: Collection[str]) -> _Tokens:
    """The text with each unit literal replaced by a number. `names` are variables that the formula calls without a
    prefix: a letter that is one of them is no unit."""
    out = _Tokens()
    i = len(src) - len(src.lstrip())
    n = len(src.rstrip())
    while i < n:
        c = src[i]
        if c in "'\"":  # copy a string literal untouched
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            j = min(j + 1, n)
            out.copy(src, i, j)
            i = j
            continue
        prev = src[i - 1] if i else ""
        starts = (c.isdigit() or c == ".") and not (prev.isalnum() or prev in ("_", "."))
        number = _NUMBER_RE.match(src, i) if starts else None
        if number is not None and number.end() > i:
            end = number.end()
            found = _unit_after(src, i, end, names)
            if found is None:
                out.copy(src, i, end)
                i = end
                continue
            unit, stop, words = found
            value = quantity.literal(float(number.group(0)), unit)
            assert value is not None
            out.add_literal(value, i, stop)
            out.words.update(words)
            i = stop
            continue
        out.copy(src, i, i + 1)
        i += 1
    return out


def _unit_after(src: str, start: int, i: int, names: Collection[str]) -> tuple[str, int, list[str]] | None:
    """The unit behind the number src[start:i] as (unit text, column behind it, its words), None without one. The
    longest text that is a unit wins, so 10mm/2 is 10 mm divided by 2 and 10mm/s a speed."""
    number = src[start:i]
    first = i
    while first < len(src) and src[first] in " \t":
        first += 1
    word = _WORD_RE.match(src, first)
    if word is None:
        return None
    if first > i and (
        word.group() in _KEYWORDS or _is_call(src, word.end()) or quantity.literal(1.0, word.group()) is None
    ):
        return None  # "1 in x", "2 and y": not a unit; anything else is for the parser to report
    words = [word]
    while len(words) < _MAX_WORDS:
        end = words[-1].end()
        if src[end : end + 1] not in ("*", "/") or src.startswith("**", end):
            break
        word = _WORD_RE.match(src, end + 1)
        if word is None or _is_call(src, word.end()):
            break
        words.append(word)
    for k in range(len(words), 0, -1):
        end = words[k - 1].end()
        text = src[first:end]
        used = [w.group() for w in words[:k]]
        taken = [w for w in used if w in names]
        if taken and (k == 1 or units.readings(text)):
            apart = (
                f"{number}*{text}"
                if k == 1
                else f"{number}{used[0]} {src[words[0].end()]} {src[words[1].start() : end]}"
            )
            msg = f"{taken[0]!r} is a variable here and a unit in {number}{text}: write {apart} for the variable"
            raise _invalid(msg, src, first, f"write {apart}")
        if taken or quantity.literal(1.0, text) is None:
            continue
        if k > 1 and src[end:].lstrip().startswith("**"):  # N/mm**2: the power belongs to mm, as in any formula
            raised = _POWER_RE.match(src, end)
            power = f"{text}^{raised.group(1)}" if raised else ""
            if raised is None or quantity.literal(1.0, power) is None:
                raise _invalid(f"write ({number}{text})**n to raise the whole value", src, end)
            return power, raised.end(), used
        return text, end, used
    unknown = words[0].group()[:40]
    close = units.close_spellings(unknown)
    hint = f" (did you mean {', '.join(close)}?)" if close else ""
    hint = f": write {number}*{unknown} for the variable" if unknown in names else hint
    raise _invalid(f"unknown unit {unknown!r} in a literal{hint}", src, first, _FIX_WORD)


def _is_call(src: str, end: int) -> bool:
    """Whether a word that ends here is a function or a path: 10mm/min(2, 3), 10mm/s.data.n."""
    return src[end : end + 1] in ("(", ".", "[")


class _Checker:
    """Checks every node on its own (iteratively, so deep expressions cannot exhaust the interpreter stack)."""

    def __init__(self, src: str, cols: Sequence[int]) -> None:
        self.src = src
        self.cols = cols

    def col(self, node: ast.AST) -> int | None:
        off = getattr(node, "col_offset", None)
        if off is None:
            return None
        return self.cols[off] if 0 <= off < len(self.cols) else off

    def fail(self, node: ast.AST, msg: str, fix: str = _FIX) -> CadError:
        return _invalid(msg, self.src, self.col(node), fix)

    def check(self, node: ast.AST) -> None:
        if not isinstance(node, _ALLOWED_NODES):
            raise self.fail(node, f"{type(node).__name__} is not allowed")
        if isinstance(node, ast.Constant) and (
            isinstance(node.value, complex) or not isinstance(node.value, (int, float, str, bool, type(None)))
        ):
            raise self.fail(node, f"constant {node.value!r} is not allowed")
        if isinstance(node, ast.Name) and node.id.startswith("_"):
            raise self.fail(node, f"name {node.id!r} is not allowed (no private or dunder names)")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise self.fail(node, f"attribute {node.attr!r} is not allowed (no private or dunder access)")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
                name = node.func.id if isinstance(node.func, ast.Name) else ast.unparse(node.func)
                raise self.fail(node, f"call of {name!r} is not allowed (functions: {' '.join(FUNCTIONS)})")
            if node.keywords or any(isinstance(a, ast.Starred) for a in node.args):
                raise self.fail(node, "keyword and star arguments are not allowed")
            least, most = _ARGUMENTS.get(node.func.id, (1, 1))
            if len(node.args) < least or (most and len(node.args) > most):
                takes = f"{least} or more" if not most else f"{least} or {most}" if most > least else str(least)
                plural = "" if takes == "1" else "s"
                raise self.fail(node, f"{node.func.id}() takes {takes} value{plural}, not {len(node.args)}")
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            exponent = node.right
            if isinstance(exponent, ast.UnaryOp) and isinstance(exponent.operand, ast.Constant):
                exponent = exponent.operand
            if (
                isinstance(exponent, ast.Constant)
                and isinstance(exponent.value, (int, float))
                and abs(exponent.value) > MAX_EXPONENT
            ):
                raise self.fail(node, f"exponent {exponent.value} is over {MAX_EXPONENT}")

    def check_commas(self, tree: ast.Expression) -> None:
        """l10_h >= 20,000h is a pair of values, and a pair is true whatever it holds. Only a function can judge
        several, but no limits with a number among them."""
        judged = {id(value) for node in ast.walk(tree) if isinstance(node, ast.Call) for value in node.args}
        for node in ast.walk(tree):
            if not isinstance(node, (ast.List, ast.Tuple)):
                continue
            limits = any(isinstance(value, (ast.Compare, ast.BoolOp)) for value in node.elts)
            alone = isinstance(node, ast.Tuple) and id(node) not in judged
            if limits and (alone or any(isinstance(v, ast.Constant) and _is_number(v.value) for v in node.elts)):
                advice = _without_comma(self.src)
                raise self.fail(node, f"a comma makes several values of this limit: {advice}", advice)


def _depth(tree: ast.AST) -> int:
    deepest = 0
    stack = [(tree, 1)]
    while stack:
        node, level = stack.pop()
        deepest = max(deepest, level)
        stack.extend((child, level + 1) for child in ast.iter_child_nodes(node))
    return deepest


def _without_comma(src: str) -> str:
    """How to write a number that has a comma, such as 20,000 or 0,35."""
    found = _COMMA_RE.search(src)
    if found is None:
        return "write one comparison"
    first, *groups = found.group().split(",")
    thousands = first != "0" and all(len(group) == 3 for group in groups)
    if len(groups) > 1 and not thousands:
        return "write one comparison"
    return f"write {('' if thousands else '.').join((first, *groups))} instead of {found.group()}"


def compile_expr(src: str, names: Collection[str] = ()) -> Expr:
    """Validate and compile `src`; E_EXPR_INVALID with the column on syntax errors or forbidden constructs. `names` are
    variables that the formula calls without a prefix, where they look like units (10mm/s with a variable s);
    `evaluate` finds them by itself."""
    if not isinstance(src, str) or not src.strip():
        raise _invalid("empty expression", str(src), None)
    tokens = _read_units(src, names)
    text, cols = "".join(tokens.text), tokens.cols
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        off = (exc.offset or 1) - 1
        col = cols[off] if 0 <= off < len(cols) else (len(src) - 1 if off >= len(cols) else None)
        reason = (exc.msg or "invalid syntax").split(" (")[0]
        hint = ""
        if inch := _INCH_RE.search(src):
            hint = f" (write {inch.group(1)}in for inches: 'in' alone asks for membership)"
        elif percent := _PERCENT_RE.search(src):
            hint = f" (write {percent.group(1)}pct for percent: % is the remainder of a division)"
        raise _invalid(f"syntax error: {reason}{hint}", src, col) from None
    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_NODES:
        raise _invalid(f"more than {MAX_NODES} nodes", src, None)
    if _depth(tree) > MAX_DEPTH:
        raise _invalid(f"nested deeper than {MAX_DEPTH} levels", src, None)
    checker = _Checker(src, cols)
    for node in nodes:
        checker.check(node)
    checker.check_commas(tree)
    return Expr(src, text, tree, len(nodes), tuple(cols), tuple(tokens.ends), tokens.literals, frozenset(tokens.words))


def _int_pair(left: Any, right: Any) -> bool:
    return isinstance(left, int) and isinstance(right, int)


def _size(value: Any, cap: int) -> int:
    """Items of a list or tuple counted with their nested items (a list repeated by reference is counted every
    time it appears), characters of a string; counting stops past `cap`."""
    total = 0
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, (str, bytes)):
            total += len(item)
        elif isinstance(item, (list, tuple)):
            total += len(item)
            if total > cap:
                return total
            stack.extend(item)
        if total > cap:
            return total
    return total


# The functions that compute one number from plain numbers. A caller with arrays passes its own (gen.vessel).
_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "abs": abs,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "radians": math.radians,
    "degrees": math.degrees,
    "exp": math.exp,
    "log": math.log,
}
_ARITHMETIC: dict[type, Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_ORDER: dict[type, Callable[[Any, Any], bool]] = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}
_VERBS: dict[type, str] = {ast.Add: "added", ast.Sub: "subtracted"}


def _checks_view(value: Any) -> Any:
    """checks as a mapping id -> {status, value, limit, margin, ...} (from a Table or a list of check records)."""
    if isinstance(value, Mapping) and set(value) == {"cols", "rows"}:
        cols = list(value["cols"])
        return {row[0]: dict(zip(cols, row)) for row in value["rows"] if row}
    if isinstance(value, (list, tuple)):
        out = {}
        for c in value:
            record = dataclasses.asdict(c) if dataclasses.is_dataclass(c) and not isinstance(c, type) else c
            if isinstance(record, Mapping) and "id" in record:
                out[record["id"]] = dict(record)
        return out
    return value


@dataclass(frozen=True)
class _At:
    """A value reached by a path of names, and the unit that its name ends in."""

    value: Any
    ending: Ending = ()
    measured: bool = False  # inside the result of an operation, where an ending always is a unit
    steps: bool = False  # the steps of a recipe by name: part_m is a step, not a length


class _List:
    """A list reached by a path: its items count in the unit of its name."""

    def __init__(self, at: _At) -> None:
        self.at = at

    def __len__(self) -> int:
        return len(self.at.value)


class _Text(str):
    """A text reached by a path. It is a number in the unit of its name once a formula calculates with it."""

    at: _At


def _is_number(value: Any) -> bool:
    return isinstance(value, Quantity) or (isinstance(value, (int, float)) and not isinstance(value, bool))


def _sure(symbol: str | None) -> Ending:
    return () if symbol is None else ((symbol, Trust.SURE),)


def _written_numbers(node: ast.AST) -> quantity.Factors:
    """The numbers that a part of a formula without names is a product of, with their powers: ((60, 1), (60, 1)) for
    60*60. One that is calculated (2 + 3, len(x)) is a number of pieces and none of them."""
    if isinstance(node, ast.Constant):
        return ((abs(float(node.value)), 1),) if _is_number(node.value) and node.value else ()
    if isinstance(node, ast.Name):
        return ((math.pi, 1),) if node.id == "pi" else ()
    if isinstance(node, ast.UnaryOp):
        return _written_numbers(node.operand)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.Div)):
        sign = 1 if isinstance(node.op, ast.Mult) else -1
        return (*_written_numbers(node.left), *((n, p * sign) for n, p in _written_numbers(node.right)))
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow) and isinstance(node.left, ast.Constant):
        exponent = node.right.operand if isinstance(node.right, ast.UnaryOp) else node.right
        if isinstance(exponent, ast.Constant) and _is_number(exponent.value) and abs(exponent.value) <= 12:
            sign = -1 if isinstance(node.right, ast.UnaryOp) and isinstance(node.right.op, ast.USub) else 1
            return tuple((n**exponent.value, sign) for n, _ in _written_numbers(node.left))
    return ()


def _holds_number(text: str) -> bool:
    try:
        quantity.number_of_text(text)
    except ValueError:
        return False
    return True


class _Evaluator:
    def __init__(
        self, expr: Expr, env: Mapping[str, Any], functions: Mapping[str, Callable[..., Any]] | None = None
    ) -> None:
        given = {w: env.get(w) for w in expr.words}
        taken = [w for w, v in given.items() if _is_number(v) or (isinstance(v, str) and _holds_number(v))]
        self.expr = compile_expr(expr.src, taken) if taken else expr
        self.env = env
        self.functions = {**_FUNCTIONS, **(functions or {})}

    # -- errors ---------------------------------------------------------------------------------------------------
    def fail(self, node: ast.AST, msg: str, fix: str = _FIX) -> CadError:
        off = getattr(node, "col_offset", None)
        col = None
        if off is not None:
            col = self.expr.cols[off] if 0 <= off < len(self.expr.cols) else off
        return _invalid(msg, self.expr.src, col, fix)

    def written(self, node: ast.AST) -> str:
        """A part of the formula as the user wrote it."""
        start, end = getattr(node, "col_offset", 0), getattr(node, "end_col_offset", 0)
        if self.expr.text.isascii() and "\n" not in self.expr.text and 0 <= start < end <= len(self.expr.cols):
            text = self.expr.src[self.expr.cols[start] : self.expr.ends[end - 1]]
        else:
            text = ast.unparse(node)
        return text if len(text) <= 40 else text[:37] + "..."

    def unfit(self, exc: UnitError, node: ast.AST, left: ast.AST, right: ast.AST, verb: str) -> CadError:
        """The error for two sides whose units do not fit."""
        if isinstance(exc, KindError) and exc.b is not None:
            a, b = quantity.describe(exc.a), quantity.describe(exc.b)
            msg = f"{self.written(left)} is {a}, {self.written(right)} {b}: they cannot be {verb}"
            if verb in _VERBS.values() and not (exc.a.literal or exc.b.literal):
                return self.fail(node, msg, _FIX_SUM)
        elif isinstance(exc, KindError):
            msg = f"{self.written(node)}: {quantity.describe(exc.a)} stands where a plain number is needed"
        else:
            msg = str(exc)
        return self.fail(node, msg, exc.advice if isinstance(exc, StepError) else _FIX_UNITS)

    # -- names ----------------------------------------------------------------------------------------------------
    def name(self, node: ast.Name) -> Any:
        ident = node.id
        if ident in PIPELINE_ROOTS or ident in ENVELOPE_ROOTS:
            if ident not in self.env:
                raise self.fail(node, f"name {ident!r} is not available here")
            value = self.env[ident]
            return _checks_view(value) if ident == "checks" else value
        if ident in self.env:
            return self.env[ident]
        data = self.env.get("data")
        if isinstance(data, Mapping) and ident in data:
            return data[ident]
        known = list(data) if isinstance(data, Mapping) else []
        close = difflib.get_close_matches(ident, known + [k for k in self.env if k != "data"], n=3, cutoff=0.6)
        hint = f" (did you mean {', '.join(close)}?)" if close else ""
        raise self.fail(node, f"unknown name {ident!r}{hint}")

    def member(self, node: ast.AST, obj: Any, key: Any) -> Any:
        if isinstance(obj, Mapping):
            if key in obj:
                return obj[key]
            keys = [str(k) for k in obj]
            close = difflib.get_close_matches(str(key), keys, n=3, cutoff=0.6)
            hint = f" (did you mean {', '.join(close)}?)" if close else ""
            raise self.fail(node, f"no key {key!r}{hint}")
        if (
            isinstance(key, str)
            and dataclasses.is_dataclass(obj)
            and not isinstance(obj, type)
            and key in {f.name for f in dataclasses.fields(obj)}
        ):
            return getattr(obj, key)
        if isinstance(obj, (list, tuple, str)) and isinstance(key, (int, slice)) and not isinstance(key, bool):
            try:
                return obj[key]
            except IndexError:
                raise self.fail(node, f"index {key} is out of range (length {len(obj)})") from None
        raise self.fail(node, f"cannot read {key!r} of a {type(obj).__name__}")

    def path(self, node: ast.AST) -> _At:
        """The value of a name, attribute or subscript. The last ending of the path that is a unit counts, so size_mm[0]
        and wall_mm.min are in mm; a `value` beside a `unit` has that unit (checks, calc.expr, meta.units)."""
        if isinstance(node, ast.Name):
            value = self.name(node)
            data, steps = self.env.get("data"), self.env.get("steps")
            if node.id in ("steps", "baseline"):
                return _At(value, measured=True, steps=True)
            own = isinstance(data, Mapping) and node.id in data
            if not own and isinstance(steps, Mapping) and node.id in steps:
                return _At(value, measured=True)
            return self.ending(node.id, _At(data if own else None, measured=own or node.id in ENVELOPE_ROOTS), value)
        if not isinstance(node, (ast.Attribute, ast.Subscript)):
            value = self.visit(node)
            return _At(value if isinstance(value, (list, tuple)) else self.raw(value))
        parent = self.path(node.value)
        if isinstance(node, ast.Attribute):
            return self.ending(node.attr, parent, self.member(node, parent.value, node.attr))
        if isinstance(node.slice, ast.Slice):
            s = node.slice
            parts = (None if p is None else self.raw(self.visit(p)) for p in (s.lower, s.upper, s.step))
            key: Any = slice(*parts)
        else:
            key = self.raw(self.visit(node.slice))
        value = self.member(node, parent.value, key)
        return self.ending(key, parent, value) if isinstance(key, str) else replace(parent, value=value)

    def ending(self, key: str, parent: _At, value: Any) -> _At:
        if parent.steps:
            return _At(value, measured=True)
        record = parent.value
        # somebody chose the names of joints, of the outputs of a recipe and of the variables of a search
        measured = parent.measured and key not in ("pose", "outputs", "best") and not key.endswith("_pose")
        if key in ("value", "limit", "margin") and isinstance(record, Mapping):
            unit = record.get("unit")
            if isinstance(unit, str) and quantity.is_unit(unit):
                return _At(value, _sure(unit), measured)
        found = _sure(units.suffix_of(key)) if parent.measured else ending(key)
        return _At(value, found or parent.ending, measured)

    def read(self, at: _At) -> Any:
        """The value for a formula: numbers with their unit, lists and texts with the ending of their name."""
        value = at.value
        if isinstance(value, (bool, Quantity)) or value is None:
            return value
        if isinstance(value, str):
            text = _Text(value)
            text.at = at
            return text
        if isinstance(value, (list, tuple)):
            return _List(at)
        if isinstance(value, (int, float)) or hasattr(value, "dtype"):
            return quantity.named(value, at.ending)
        return value

    def items(self, value: Any) -> list[Any]:
        """The items of a list for a formula."""
        if isinstance(value, _List):
            return [self.read(replace(value.at, value=v)) for v in value.at.value]
        return list(value)

    def number(self, node: ast.AST, value: Any) -> Any:
        """A value that a formula calculates with: a text has to hold a number."""
        if not isinstance(value, str):
            return value
        try:
            found = quantity.number_of_text(value)
        except ValueError as exc:
            raise self.fail(node, str(exc), _FIX_TEXT) from None
        at = getattr(value, "at", None)
        if at is None:
            return found
        if not isinstance(found, Quantity):
            return self.read(replace(at, value=found))
        sure = tuple((symbol, trust) for symbol, trust in at.ending if trust is Trust.SURE)
        if not sure:
            return found
        try:
            return quantity.named(quantity.in_unit(found, sure), sure)
        except KindError as exc:
            wanted = quantity.describe(exc.a)
            raise self.fail(node, f"{self.written(node)} is {str(value)!r}, not {wanted}", _FIX_UNITS) from None

    # -- results --------------------------------------------------------------------------------------------------
    def raw(self, value: Any) -> Any:
        """The value without what is known about its unit."""
        return self.result(value, ())

    def result(self, value: Any, unit: Ending) -> Any:
        """The plain value, its numbers in `unit` (see `evaluate`)."""
        if isinstance(value, Quantity):
            try:
                return quantity.in_unit(value, unit) if unit else value.number
            except KindError as exc:
                found, wanted = quantity.describe(exc.b), quantity.describe(exc.a)
                raise self.fail(self.expr.tree.body, f"the formula gives {found}, not {wanted}", _FIX_UNITS) from None
            except UnitError as exc:
                body = self.expr.tree.body
                raise self.unfit(exc, body, body, body, "") from None
        if isinstance(value, _List):
            if not unit or not value.at.ending or value.at.ending == unit:
                return value.at.value
            return [self.result(v, unit) for v in self.items(value)]
        if isinstance(value, (list, tuple)):
            return type(value)(self.result(v, unit) for v in value)
        return str(value) if isinstance(value, _Text) else value

    # -- evaluation -----------------------------------------------------------------------------------------------
    def visit(self, node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return self.visit(node.body)
        if isinstance(node, (ast.Constant, ast.UnaryOp)):
            written = self.expr.literals.get((node.lineno, node.col_offset))
            if written is not None:
                return written
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name) and node.id == "pi":
            return math.pi
        if isinstance(node, (ast.Name, ast.Attribute, ast.Subscript)):
            return self.read(self.path(node))
        if isinstance(node, (ast.List, ast.Tuple)):
            items = [self.visit(e) for e in node.elts]
            return items if isinstance(node, ast.List) else tuple(items)
        if isinstance(node, ast.BoolOp):
            value: Any = None
            for operand in node.values:
                value = self.visit(operand)
                if isinstance(node.op, ast.And) and not value:
                    return value
                if isinstance(node.op, ast.Or) and value:
                    return value
            return value
        if isinstance(node, ast.UnaryOp):
            operand = self.visit(node.operand)
            if isinstance(node.op, ast.Not):
                return not operand
            operand = self.number(node.operand, operand)
            sign: Callable[[Any], Any] = operator.neg if isinstance(node.op, ast.USub) else operator.pos
            try:
                return replace(operand, n=sign(operand.n)) if isinstance(operand, Quantity) else sign(operand)
            except TypeError as exc:
                raise self.fail(node, str(exc)) from None
        if isinstance(node, ast.BinOp):
            return self.binop(node)
        if isinstance(node, ast.Compare):
            left_node, left = node.left, self.visit(node.left)
            for op, right_node in zip(node.ops, node.comparators):
                right = self.visit(right_node)
                if not self.compare(node, op, (left_node, left), (right_node, right)):
                    return False
                left_node, left = right_node, right
            return True
        if isinstance(node, ast.Call):
            assert isinstance(node.func, ast.Name)
            name = node.func.id
            args = [self.visit(a) for a in node.args]
            try:
                return self.call(node, name, args)
            except UnitError as exc:
                if isinstance(exc, KindError) and exc.b is not None:
                    a, b = quantity.describe(exc.a), quantity.describe(exc.b)
                    raise self.fail(node, f"{name}() of {a} and {b}: different kinds", _FIX_UNITS) from None
                raise self.unfit(exc, node, node, node, "") from None
            except (TypeError, ValueError, ArithmeticError) as exc:  # log(5, 1) divides by zero
                raise self.fail(node, f"{name}(): {exc}") from None
        raise self.fail(node, f"{type(node).__name__} is not allowed")

    def call(self, node: ast.Call, name: str, args: list[Any]) -> Any:
        if name == "len":
            return len(*args)
        if name in ("all", "any"):
            return (all if name == "all" else any)(*(self.items(a) for a in args))
        if name in ("min", "max", "sum"):
            if len(args) == 1 and _plain_items(args[0]):  # one unit for all: no need to look at every item
                at = args[0].at
                return self.read(replace(at, value={"min": min, "max": max, "sum": sum}[name](at.value)))
            listed = len(args) == 1 or name == "sum"
            if listed:
                items = self.items(args[0])
                nodes: list[ast.AST] = [node.args[0]] * len(items)
            else:
                items, nodes = args, list(node.args)
            return self.fold(name, args[1:] if listed else [], [self.number(n, x) for n, x in zip(nodes, items)])
        args = [self.number(n, x) for n, x in zip(node.args, args)]
        fn = self.functions.get(name)
        if name == "round":
            if len(args) == 2:
                args[1] = self.raw(args[1])
                if not isinstance(args[1], int) or abs(args[1]) > MAX_ROUND_DIGITS:
                    raise self.fail(node, f"round(): ndigits must be an integer within +-{MAX_ROUND_DIGITS}")
            if not isinstance(args[0], Quantity):
                return round(*args)
            whole = quantity.at_home(args[0])
            return replace(whole, n=round(whole.n, *args[1:]))
        if name == "within":
            x, target, tol = args
            a, b, _ = quantity.align(quantity.distance(x, target), tol)
            return bool(a <= b)
        assert fn is not None
        if not any(isinstance(a, Quantity) for a in args) and name not in ("radians", "degrees"):
            return fn(*args)
        if name == "abs":
            (x,) = args
            return replace(x, n=fn(x.n))
        if name == "sqrt":
            (x,) = args
            n, kind = quantity.power(x, 0.5)
            return replace(kind, n=fn(n))
        if name in ("radians", "degrees"):
            (x,) = args
            return (quantity.radians if name == "radians" else quantity.degrees)(x, fn)
        return Quantity(fn(*(quantity.pure(a) for a in args)))

    def fold(self, name: str, start: list[Any], items: list[Any]) -> Any:
        """min, max or sum of numbers, in the unit of the first that has one from a name."""
        if not any(isinstance(x, Quantity) for x in items):
            return {"min": min, "max": max, "sum": sum}[name](items, *start)
        best = items[0] if not start else self.fold("sum", [], [*start, items[0]])
        for x in items[1:]:
            a, b, kind = quantity.align(best, x, "+" if name == "sum" else "")
            best = replace(kind, n=a + b if name == "sum" else self.functions[name](a, b))
        return best

    def binop(self, node: ast.BinOp) -> Any:
        left = self.visit(node.left)
        right = self.visit(node.right)
        op = node.op
        if isinstance(op, ast.Mod) and isinstance(left, (str, bytes)):
            raise self.fail(node, "string formatting with '%' is not allowed")
        if any(isinstance(x, (_List, list, tuple)) for x in (left, right)):  # [vars.s] * 3
            sides = [
                x if isinstance(x, tuple) else self.items(x) if _is_list(x) else self.raw(x) for x in (left, right)
            ]
            return self.arithmetic(node, *sides)
        left, right = self.number(node.left, left), self.number(node.right, right)
        if not isinstance(left, Quantity) and not isinstance(right, Quantity):
            return self.arithmetic(node, left, right)
        try:
            if isinstance(op, ast.Pow):
                b: Any = quantity.pure(right)
                a, kind = quantity.power(left, b) if isinstance(left, Quantity) else (left, Quantity(None))
            elif isinstance(op, ast.Mult) or (
                isinstance(op, (ast.Div, ast.FloorDiv)) and not _one_kind(op, left, right)
            ):
                written = _written_numbers(node.right if isinstance(left, Quantity) else node.left)
                a, b, kind = quantity.product(left, right, 1 if isinstance(op, ast.Mult) else -1, written)
            else:
                a, b, kind = quantity.align(left, right, {ast.Add: "+", ast.Sub: "-"}.get(type(op), ""))
                if isinstance(op, ast.FloorDiv):
                    kind = Quantity(None)
        except UnitError as exc:
            raise self.unfit(exc, node, node.left, node.right, _VERBS.get(type(op), "divided")) from None
        except (TypeError, OverflowError, ValueError) as exc:
            raise self.fail(node, str(exc)) from None
        return replace(kind, n=self.arithmetic(node, a, b))

    def arithmetic(self, node: ast.BinOp, left: Any, right: Any) -> Any:
        """The operation on plain values, with bounded results."""
        op = node.op
        try:
            if isinstance(op, ast.Pow):
                if isinstance(right, (int, float)) and abs(right) > MAX_EXPONENT:
                    raise self.fail(node, f"exponent {right} is over {MAX_EXPONENT}")
                if _int_pair(left, right) and right > 0 and max(1, abs(left).bit_length()) * right > MAX_INT_BITS:
                    raise self.fail(node, f"the result would exceed {MAX_INT_BITS} bits")
            if isinstance(op, ast.Mult):
                if _int_pair(left, right) and abs(left).bit_length() + abs(right).bit_length() > MAX_INT_BITS:
                    raise self.fail(node, f"the result would exceed {MAX_INT_BITS} bits")
                for seq, times in ((left, right), (right, left)):
                    if (
                        isinstance(seq, (list, tuple))
                        and isinstance(times, int)
                        and _size(seq, MAX_SEQUENCE) * times > MAX_SEQUENCE
                    ):
                        raise self.fail(node, f"a repetition longer than {MAX_SEQUENCE} items")
            result = _ARITHMETIC[type(op)](left, right)
        except ZeroDivisionError:
            raise self.fail(node, "division by zero") from None
        except (TypeError, OverflowError, ValueError) as exc:
            raise self.fail(node, str(exc)) from None
        if isinstance(result, complex):
            raise self.fail(node, "the result is not a real number")
        return result

    def compare(self, node: ast.AST, op: ast.cmpop, left: tuple[ast.AST, Any], right: tuple[ast.AST, Any]) -> bool:
        a, b = left[1], right[1]
        try:
            if isinstance(op, (ast.In, ast.NotIn)):
                return self.contains(a, b) is isinstance(op, ast.In)
            if isinstance(op, (ast.Eq, ast.NotEq)):
                return self.equal(left, right) is isinstance(op, ast.Eq)
            a, b = self.number(left[0], a), self.number(right[0], b)
            if isinstance(a, Quantity) or isinstance(b, Quantity):
                if _is_list(a) or _is_list(b):
                    raise TypeError("a list and a number")
                a, b, _ = quantity.align(a, b)
            else:
                a, b = self.raw(a), self.raw(b)
            return bool(_ORDER[type(op)](a, b))
        except UnitError as exc:
            raise self.unfit(exc, node, left[0], right[0], "compared") from None
        except TypeError as exc:
            raise self.fail(node, f"cannot compare: {exc}") from None

    def equal(self, left: tuple[ast.AST, Any], right: tuple[ast.AST, Any]) -> bool:
        """Two texts are equal letter by letter; a text that holds a number equals that number."""
        a, b = left[1], right[1]
        if isinstance(a, str) != isinstance(b, str) and (_is_number(a) or _is_number(b)):
            if not isinstance(a, str):
                return self.equal(right, left)
            try:
                a = self.number(left[0], a)
            except CadError:
                return False
        if _is_number(a) and _is_number(b) and (isinstance(a, Quantity) or isinstance(b, Quantity)):
            a, b, _ = quantity.align(a, b)
        return bool(self.raw(a) == self.raw(b))

    def contains(self, item: Any, items: Any) -> bool:
        if not _is_list(items) or not isinstance(item, Quantity) or item.unit is None:
            try:
                return bool(self.raw(item) in self.raw(items))
            except TypeError:
                if not _is_number(items):
                    raise
                raise TypeError("'in' needs a list or a text on its right; an inch is written 1in") from None
        if _plain_items(items):
            try:
                same = quantity.align(self.read(replace(items.at, value=0)), item)[1]
            except KindError:
                return False
            return same in items.at.value
        node = self.expr.tree.body
        for x in self.items(items):
            try:
                if self.equal((node, item), (node, x)):
                    return True
            except KindError:  # an item of another kind is another value
                continue
        return False

    def cancelled(self, node: ast.AST) -> bool:
        """Whether a value is the rounding error of a difference (0.1 + 0.2 - 0.3) or of a zero of sin, cos or tan."""
        if isinstance(node, ast.UnaryOp) and not isinstance(node.op, ast.Not):
            return self.cancelled(node.operand)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Mult, ast.Div)):
            return self.cancelled(node.left) or (isinstance(node.op, ast.Mult) and self.cancelled(node.right))
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
            sides = [self.number(n, self.visit(n)) for n in (node.left, node.right)]
            if not all(_is_number(x) for x in sides):
                return False
            a, b, _ = quantity.align(*sides, "+" if isinstance(node.op, ast.Add) else "-")
            left = a + b if isinstance(node.op, ast.Add) else a - b
            return bool(0 < abs(left) <= _NOISE * max(abs(a), abs(b)))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("sin", "cos", "tan"):
            x = quantity.pure(self.number(node.args[0], self.visit(node.args[0])))
            return bool(0 < abs(self.functions[node.func.id](x)) <= _NOISE * max(1.0, abs(x)))
        return False

    def sides(self, body: ast.Compare) -> tuple[list[Any], str]:
        """The values of a comparison and the unit that its numbers count in ("" without one): that of a metric when one
        side is only its name."""
        nodes = [body.left, *body.comparators]
        values = [self.visit(n) for n in nodes]
        texts = [isinstance(v, str) for v in values]
        if all(texts) and all(isinstance(op, (ast.Eq, ast.NotEq)) for op in body.ops):
            return [self.raw(v) for v in values], ""  # compared letter by letter
        if not all(_holds_number(v) if text else _is_number(v) for v, text in zip(values, texts)):
            return [self.raw(v) for v in values], ""
        values = [self.number(n, v) for n, v in zip(nodes, values)]
        paths = [i for i, n in enumerate(nodes) if isinstance(n, (ast.Name, ast.Attribute, ast.Subscript))]
        named = [i for i, v in enumerate(values) if isinstance(v, Quantity) and v.named]
        lead = next((i for i in paths if i in named), (named or paths or [0])[0])
        try:
            # the leading value as it counts beside the others: h / min is a number there
            pairs = {i: quantity.align(values[lead], v) for i, v in enumerate(values) if i != lead}
        except UnitError:
            return [self.raw(v) for v in values], ""
        own, _, kind = next(iter(pairs.values()))
        return [own if i == lead else pairs[i][1] for i in range(len(values))], quantity.key_of(kind)


def _plain_items(value: Any) -> bool:
    """Whether a list from the results holds nothing but numbers."""
    return isinstance(value, _List) and all(type(v) in (int, float) for v in value.at.value)


def _is_list(value: Any) -> bool:
    return isinstance(value, (_List, list, tuple))


def _one_kind(op: ast.operator, a: Any, b: Any) -> bool:
    """Whether a // b counts how often one length fits into another."""
    units_ = [x.unit.powers for x in (a, b) if isinstance(x, Quantity) and x.unit is not None]
    return isinstance(op, ast.FloorDiv) and len(units_) == 2 and units_[0] == units_[1]


def evaluate(
    expr: Expr,
    env: Mapping[str, Any],
    unit: str | Ending | None = None,
    *,
    functions: Mapping[str, Callable[..., Any]] | None = None,
) -> Any:
    """Evaluate a compiled expression over `env` in O(nodes), with the name resolution order of section 4.14.

    Numbers come back plain: in the unit that the names of the formula count in, in the standard unit when only
    literals gave one, or in `unit`, that of the parameter or output they are for: a symbol, or what `core.endings`
    reads from its name. `functions` replace those of the language for values that are arrays (np.sin, np.minimum)."""
    evaluator = _Evaluator(expr, env, functions)
    wanted = _sure(unit) if unit is None or isinstance(unit, str) else unit
    return evaluator.result(evaluator.visit(evaluator.expr.tree), wanted)


def evaluate_with_unit(expr: Expr, env: Mapping[str, Any]) -> tuple[Any, str]:
    """The value of `evaluate` and its unit as a symbol ("mm", "g/mm3"); "" for a pure number, a text or a truth value,
    and when numbers without a unit leave it open. A value that is nothing but rounding error is 0."""
    evaluator = _Evaluator(expr, env)
    value = evaluator.visit(evaluator.expr.tree)
    if (rate := quantity.rate_of(value)) is not None:
        return rate
    items = evaluator.items(value) if _is_list(value) and value else [value]
    symbols = {quantity.symbol_of(v) for v in items}
    plain = 0 if evaluator.cancelled(evaluator.expr.tree.body) else evaluator.raw(value)
    return plain, symbols.pop() if len(symbols) == 1 else ""


def judge(expr: Expr, env: Mapping[str, Any]) -> tuple[Any, list[Any], str]:
    """The value of `evaluate`, the sides of a comparison with their numbers in one unit (none for another expression),
    and the symbol of that unit, "" when nothing says it."""
    ev = _Evaluator(expr, env)
    body = ev.expr.tree.body
    result = ev.raw(ev.visit(body))
    return (result, *(ev.sides(body) if isinstance(body, ast.Compare) else ([], "")))


def explain(expr: Expr, env: Mapping[str, Any]) -> dict[str, Any]:
    """{"expr", "lhs", "rhs", "result"} for a failed assertion: the two sides of a comparison (rhs is a list for
    chained comparisons) with numbers in one unit, None for other expressions."""
    result, sides, _ = judge(expr, env)
    lhs, *values = sides or [None, None]
    return {"expr": expr.src, "lhs": lhs, "rhs": values[0] if len(values) == 1 else values, "result": result}


def reads(expr: Expr, env: Mapping[str, Any]) -> dict[str, Any]:
    """What an expression reads from `env`: {"verdict": "pass", "outputs.wall": None, ...}, each path as it is written.
    A path that leads nowhere is left out."""
    ev = _Evaluator(expr, env)
    found: dict[str, Any] = {}
    todo: list[ast.AST] = [ev.expr.tree.body]
    while todo:
        node = todo.pop()
        if isinstance(node, (ast.Name, ast.Attribute, ast.Subscript)):
            with contextlib.suppress(CadError):
                found[ast.unparse(node)] = ev.path(node).value
        else:
            todo.extend(node.args if isinstance(node, ast.Call) else ast.iter_child_nodes(node))
    return found


def names(expr: Expr) -> set[str]:
    """The steps.* and baseline.* names an expression references (pipeline DAG edges): {"steps.mass", ...}."""
    found: set[str] = set()
    for node in ast.walk(expr.tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id in ("steps", "baseline"):
                found.add(f"{node.value.id}.{node.attr}")
        elif (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Name)
            and node.value.id in ("steps", "baseline")
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, str)
        ):
            found.add(f"{node.value.id}.{node.slice.value}")
    return found
