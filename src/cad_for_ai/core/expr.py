"""The expression language (section 4.14) for assertions, `calc.expr`, intents and rule packs.

Parsed with ast.parse(mode="eval") after a unit-literal pre-tokenizer ("0.35mm", "2deg", "1.5kN", "20MPa" become
internal units). Allowed: and or not, unary - +, + - * / // % ** (|exponent| <= 64), comparisons incl. chained,
in / not in; numbers, strings, True False None, lists and tuples; attribute paths and subscripts; calls of
FUNCTIONS only and the constant pi. Names resolve in order: vars.<x> and item.<x>; steps.<id>.<path> and
baseline.<id>.<path>; envelope paths data checks verdict findings models files (and ok, error, warn, summary, so
regression cases can assert on error envelopes); a variable given directly in the environment; a bare metric name
as data.<name>. Dunder access, lambdas, comprehensions and other calls raise E_EXPR_INVALID. There is no eval
anywhere: the checked tree is interpreted node by node.

Evaluation stays O(nodes) because results are bounded, not only exponents: integers from ** and * stay within
MAX_INT_BITS bits, repetitions within MAX_SEQUENCE items (nested items counted), round() takes |ndigits| <=
MAX_ROUND_DIGITS, and '%' never formats strings; each excess raises E_EXPR_INVALID.
"""

from __future__ import annotations

import ast
import dataclasses
import difflib
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from cad_for_ai.core.errors import CadError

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
    "explain",
    "names",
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
_UNIT_CHARS = re.compile(r"[A-Za-z][A-Za-z0-9_/*^]*")


@dataclass(frozen=True)
class Expr:
    """A validated expression: the source, the text after unit-literal conversion, and its checked AST."""

    src: str
    text: str
    tree: ast.Expression
    nodes: int
    cols: tuple[int, ...] = ()  # for each character of `text`, its 0-based column in `src`


def _invalid(msg: str, src: str, col: int | None) -> CadError:
    where = f" at col {col + 1}" if col is not None else ""
    shown = src if len(src) <= 80 else src[:77] + "..."
    err = CadError("E_EXPR_INVALID", f"{msg}{where} in {shown!r}", _FIX)
    err.column = None if col is None else col + 1  # type: ignore[attr-defined]
    return err


def _convert_units(src: str) -> tuple[str, list[int]]:
    """Replace unit literals by numbers in internal units; returns the text and its column map into `src`."""
    from cad_for_ai.core import units

    out: list[str] = []
    cols: list[int] = []
    i = 0
    n = len(src)
    while i < n:
        c = src[i]
        if c in "'\"":  # copy a string literal untouched
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            j = min(j + 1, n)
            out.append(src[i:j])
            cols.extend(range(i, j))
            i = j
            continue
        prev = src[i - 1] if i else ""
        starts = (c.isdigit() or c == ".") and not (prev.isalnum() or prev in ("_", "."))
        number = _NUMBER_RE.match(src, i) if starts else None
        if number is not None and number.end() > i:
            end = number.end()
            unit = _UNIT_CHARS.match(src, end)
            if unit is not None:
                text = unit.group(0)
                value, used = _unit_value(float(number.group(0)), text, units)
                if used is None:
                    raise _invalid(f"unknown unit {text!r} in a literal", src, end)
                literal = repr(value)
                out.append(literal)
                cols.extend([i] * len(literal))
                i = end + len(used)
                continue
            out.append(src[i:end])
            cols.extend(range(i, end))
            i = end
            continue
        out.append(c)
        cols.append(i)
        i += 1
    return "".join(out), cols


def _unit_value(number: float, text: str, units: Any) -> tuple[float, str | None]:
    """The literal's value in the internal unit of its dimension; tries the longest unit text first and backs off
    at '/' and '*' (so "10mm/2" reads as 10 mm divided by 2). Temperature spellings (C, K, F) are absolute
    temperatures ("300K" is 26.85 degc)."""
    candidates = [text]
    for k in range(len(text) - 1, 0, -1):
        if text[k] in "/*":
            candidates.append(text[:k])
    for cand in candidates:
        try:
            symbol, factor, offset = units.spelling_factor(cand, "degc")
        except CadError:
            continue
        dimension = units.dimension_of(symbol)
        internal = units.internal_unit(dimension) or symbol
        info = units.unit_info(internal)
        if not info.convertible:
            continue
        si = number * factor + offset
        return (si - info.offset) / info.si_factor, cand
    return 0.0, None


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

    def fail(self, node: ast.AST, msg: str) -> CadError:
        return _invalid(msg, self.src, self.col(node))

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


def _depth(tree: ast.AST) -> int:
    deepest = 0
    stack = [(tree, 1)]
    while stack:
        node, level = stack.pop()
        deepest = max(deepest, level)
        stack.extend((child, level + 1) for child in ast.iter_child_nodes(node))
    return deepest


def compile_expr(src: str) -> Expr:
    """Validate and compile `src`; E_EXPR_INVALID with the column on syntax errors or forbidden constructs."""
    if not isinstance(src, str) or not src.strip():
        raise _invalid("empty expression", str(src), None)
    text, cols = _convert_units(src)
    lead = len(text) - len(text.lstrip())
    text, cols = text[lead:].rstrip(), cols[lead:]
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        off = (exc.offset or 1) - 1
        col = cols[off] if 0 <= off < len(cols) else (len(src) - 1 if off >= len(cols) else None)
        reason = (exc.msg or "invalid syntax").split(" (")[0]
        raise _invalid(f"syntax error: {reason}", src, col) from None
    nodes = list(ast.walk(tree))
    if len(nodes) > MAX_NODES:
        raise _invalid(f"more than {MAX_NODES} nodes", src, None)
    if _depth(tree) > MAX_DEPTH:
        raise _invalid(f"nested deeper than {MAX_DEPTH} levels", src, None)
    checker = _Checker(src, cols)
    for node in nodes:
        checker.check(node)
    return Expr(src=src, text=text, tree=tree, nodes=len(nodes), cols=tuple(cols))


def _within(x: float, target: float, tol: float) -> bool:
    return bool(abs(x - target) <= tol)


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


_CALLS: dict[str, Any] = {
    "abs": abs,
    "min": min,
    "max": max,
    "len": len,
    "round": round,
    "sum": sum,
    "all": all,
    "any": any,
    "sqrt": math.sqrt,
    "within": _within,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "radians": math.radians,
    "degrees": math.degrees,
    "exp": math.exp,
    "log": math.log,
}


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


class _Evaluator:
    def __init__(self, expr: Expr, env: Mapping[str, Any]) -> None:
        self.expr = expr
        self.env = env

    def fail(self, node: ast.AST, msg: str) -> CadError:
        off = getattr(node, "col_offset", None)
        col = None
        if off is not None:
            col = self.expr.cols[off] if 0 <= off < len(self.expr.cols) else off
        return _invalid(msg, self.expr.src, col)

    def name(self, node: ast.Name) -> Any:
        ident = node.id
        if ident == "pi":
            return math.pi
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

    def visit(self, node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return self.visit(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return self.name(node)
        if isinstance(node, ast.Attribute):
            return self.member(node, self.visit(node.value), node.attr)
        if isinstance(node, ast.Subscript):
            obj = self.visit(node.value)
            if isinstance(node.slice, ast.Slice):
                s = node.slice
                key: Any = slice(
                    self.visit(s.lower) if s.lower else None,
                    self.visit(s.upper) if s.upper else None,
                    self.visit(s.step) if s.step else None,
                )
            else:
                key = self.visit(node.slice)
            return self.member(node, obj, key)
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
            try:
                if isinstance(node.op, ast.Not):
                    return not operand
                if isinstance(node.op, ast.USub):
                    return -operand
                return +operand
            except TypeError as exc:
                raise self.fail(node, str(exc)) from None
        if isinstance(node, ast.BinOp):
            return self.binop(node)
        if isinstance(node, ast.Compare):
            left = self.visit(node.left)
            for op, comp in zip(node.ops, node.comparators):
                right = self.visit(comp)
                if not self.compare(node, op, left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.Call):
            assert isinstance(node.func, ast.Name)
            args = [self.visit(a) for a in node.args]
            if node.func.id == "round" and len(args) == 2:
                digits = args[1]
                if not isinstance(digits, int) or abs(digits) > MAX_ROUND_DIGITS:
                    raise self.fail(node, f"round(): ndigits must be an integer within +-{MAX_ROUND_DIGITS}")
            try:
                return _CALLS[node.func.id](*args)
            except (TypeError, ValueError, OverflowError) as exc:
                raise self.fail(node, f"{node.func.id}(): {exc}") from None
        raise self.fail(node, f"{type(node).__name__} is not allowed")

    def binop(self, node: ast.BinOp) -> Any:
        left = self.visit(node.left)
        right = self.visit(node.right)
        op = node.op
        try:
            if isinstance(op, ast.Pow):
                if isinstance(right, (int, float)) and abs(right) > MAX_EXPONENT:
                    raise self.fail(node, f"exponent {right} is over {MAX_EXPONENT}")
                if _int_pair(left, right) and right > 0 and max(1, abs(left).bit_length()) * right > MAX_INT_BITS:
                    raise self.fail(node, f"the result would exceed {MAX_INT_BITS} bits")
                result = left**right
                if isinstance(result, complex):
                    raise self.fail(node, "the result is not a real number")
                return result
            if isinstance(op, ast.Mult):
                if _int_pair(left, right) and abs(left).bit_length() + abs(right).bit_length() > MAX_INT_BITS:
                    raise self.fail(node, f"the result would exceed {MAX_INT_BITS} bits")
                for seq, times in ((left, right), (right, left)):
                    if (
                        isinstance(seq, (str, list, tuple))
                        and isinstance(times, int)
                        and _size(seq, MAX_SEQUENCE) * times > MAX_SEQUENCE
                    ):
                        raise self.fail(node, f"a repetition longer than {MAX_SEQUENCE} items")
                return left * right
            if isinstance(op, ast.Add):
                return left + right
            if isinstance(op, ast.Sub):
                return left - right
            if isinstance(op, ast.Div):
                return left / right
            if isinstance(op, ast.FloorDiv):
                return left // right
            if isinstance(op, ast.Mod):
                if isinstance(left, (str, bytes)):
                    raise self.fail(node, "string formatting with '%' is not allowed")
                return left % right
        except ZeroDivisionError:
            raise self.fail(node, "division by zero") from None
        except (TypeError, OverflowError, ValueError) as exc:
            raise self.fail(node, str(exc)) from None
        raise self.fail(node, f"{type(op).__name__} is not allowed")

    def compare(self, node: ast.AST, op: ast.cmpop, left: Any, right: Any) -> bool:
        try:
            if isinstance(op, ast.Eq):
                return bool(left == right)
            if isinstance(op, ast.NotEq):
                return bool(left != right)
            if isinstance(op, ast.Lt):
                return bool(left < right)
            if isinstance(op, ast.LtE):
                return bool(left <= right)
            if isinstance(op, ast.Gt):
                return bool(left > right)
            if isinstance(op, ast.GtE):
                return bool(left >= right)
            if isinstance(op, ast.In):
                return bool(left in right)
            if isinstance(op, ast.NotIn):
                return bool(left not in right)
        except TypeError as exc:
            raise self.fail(node, f"cannot compare: {exc}") from None
        raise self.fail(node, f"{type(op).__name__} is not allowed")


def evaluate(expr: Expr, env: Mapping[str, Any]) -> Any:
    """Evaluate a compiled expression over `env` in O(nodes), with the name resolution order of section 4.14."""
    return _Evaluator(expr, env).visit(expr.tree)


def explain(expr: Expr, env: Mapping[str, Any]) -> dict[str, Any]:
    """{"expr", "lhs", "rhs", "result"} for a failed assertion: the two sides of a comparison (rhs is a list for
    chained comparisons), None for other expressions."""
    ev = _Evaluator(expr, env)
    body = expr.tree.body
    lhs: Any = None
    rhs: Any = None
    if isinstance(body, ast.Compare):
        lhs = ev.visit(body.left)
        values = [ev.visit(c) for c in body.comparators]
        rhs = values[0] if len(values) == 1 else values
    return {"expr": expr.src, "lhs": lhs, "rhs": rhs, "result": ev.visit(expr.tree)}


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
