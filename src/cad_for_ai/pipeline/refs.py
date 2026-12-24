"""$ references and `=` expressions inside step parameters (section 5.2).

A string value that starts with "$" is a reference and is replaced by the referenced value with its type:
`$<step>` (the step's primary output: models.out, else its result id; for a foreach step the list of its items'
outputs in index order), `$<step>[i]` (one item of a foreach step), `$<step>.<path>` (an envelope path such as
`$mass.data.mass_g` or `$slice.files.gcode`; for a foreach step the list of the items' values), `$vars.<name>`,
`$item.<name>`, `$inputs.<name>` (composite ops) and `$baseline.<step>.<path>`. A string value that starts with "="
is an expression (section 4.14) over vars, item, inputs, steps.<id> and baseline.<id>. Both are found anywhere in
nested lists and mappings. The value of an expression is given in the unit that the name it is for ends in:
{"time_h": "=90min"} is 1.5.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.errors import CadError

if TYPE_CHECKING:
    from cad_for_ai.core.quantity import Ending

__all__ = [
    "ROOTS",
    "DollarRef",
    "get_path",
    "is_dynamic",
    "parse_dollar",
    "resolve_value",
    "scan",
    "unit_of",
]

ROOTS = ("vars", "item", "inputs", "baseline")
_DOLLAR_RE = re.compile(r"^\$([a-z][a-z0-9_]*)((?:\[\d+\])*)((?:\.[A-Za-z0-9_]+(?:\[\d+\])*)*)$")
_SEG_RE = re.compile(r"([A-Za-z0-9_]+)((?:\[\d+\])*)")
_INDEX_RE = re.compile(r"\[(\d+)\]")


@dataclass(frozen=True)
class DollarRef:
    """A parsed $ reference: root (a step id, vars, item, inputs or baseline), item index (foreach) and path."""

    text: str
    root: str
    index: int | None
    path: tuple[str | int, ...]

    @property
    def step(self) -> str | None:
        """The step id it depends on: the root, or the step after `baseline.` (None for vars, item, inputs)."""
        if self.root == "baseline":
            return str(self.path[0]) if self.path else None
        return None if self.root in ROOTS else self.root


def parse_dollar(text: str) -> DollarRef:
    """Parse "$root[i].a.b[2]"; E_REF_SYNTAX naming the reference otherwise."""
    m = _DOLLAR_RE.match(text)
    if m is None:
        raise CadError(
            "E_REF_SYNTAX",
            f"bad reference {text!r}",
            "write $<step>, $<step>.<path>, $vars.<name>, $item.<name>, $inputs.<name> or $baseline.<step>.<path>",
        )
    root, idx, rest = m.group(1), m.group(2), m.group(3)
    indexes = [int(i) for i in _INDEX_RE.findall(idx)]
    if len(indexes) > 1:
        raise CadError("E_REF_SYNTAX", f"bad reference {text!r}: one item index at most", "write $<step>[i].<path>")
    path: list[str | int] = []
    for seg in rest.split(".")[1:]:
        sm = _SEG_RE.fullmatch(seg)
        if sm is None:  # pragma: no cover - the outer pattern already checked it
            raise CadError("E_REF_SYNTAX", f"bad reference {text!r}", "use a dotted path")
        path.append(sm.group(1))
        path.extend(int(i) for i in _INDEX_RE.findall(sm.group(2)))
    if root in ROOTS and indexes:
        raise CadError("E_REF_SYNTAX", f"bad reference {text!r}: {root} takes no item index", "write $vars.<name>")
    if root in ("vars", "item", "inputs") and not path:
        raise CadError("E_REF_SYNTAX", f"bad reference {text!r}: name the {root} entry", f"write ${root}.<name>")
    if root == "baseline" and not path:
        raise CadError("E_REF_SYNTAX", f"bad reference {text!r}: name the step", "write $baseline.<step>.<path>")
    return DollarRef(text, root, indexes[0] if indexes else None, tuple(path))


def is_dynamic(value: Any) -> bool:
    """True when `value` holds a $ reference or an = expression anywhere."""
    if isinstance(value, str):
        return value.startswith(("$", "="))
    if isinstance(value, Mapping):
        return any(is_dynamic(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(is_dynamic(v) for v in value)
    return False


def scan(value: Any) -> tuple[list[str], list[str]]:
    """The $ reference texts and the = expression sources (without "=") inside `value`."""
    dollars: list[str] = []
    exprs: list[str] = []

    def walk(v: Any) -> None:
        if isinstance(v, str):
            if v.startswith("$"):
                dollars.append(v)
            elif v.startswith("="):
                exprs.append(v[1:])
        elif isinstance(v, Mapping):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)

    walk(value)
    return dollars, exprs


def unit_of(name: str, declared: bool = False) -> Ending:
    """The units that a name can end in. The name of a parameter (`declared`) surely ends in one or none; a name that the
    user chose can end in a letter without meaning the unit, like box_h for a height."""
    from cad_for_ai.core.endings import ending
    from cad_for_ai.core.quantity import Trust
    from cad_for_ai.core.units import suffix_of

    if not declared:
        return ending(name)
    symbol = suffix_of(name)
    return () if symbol is None else ((symbol, Trust.SURE),)


def resolve_value(
    value: Any,
    dollar: Callable[[str], Any],
    expr: Callable[[str, Ending], Any],
    unit: Ending = (),
    declared: bool = False,
) -> Any:
    """`value` with every $ reference and = expression replaced (nested lists and mappings included). `expr` gets the
    source and the unit its value is for: `unit`, else that of the closest key that names one. `declared`: the keys of
    `value` are parameter names."""
    if isinstance(value, str):
        if value.startswith("$"):
            return dollar(value)
        if value.startswith("="):
            return expr(value[1:], unit)
        return value
    if isinstance(value, Mapping):
        return {k: resolve_value(v, dollar, expr, unit_of(str(k), declared) or unit) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [resolve_value(v, dollar, expr, unit) for v in value]
    return value


def get_path(obj: Any, path: tuple[str | int, ...], text: str = "") -> Any:
    """The value at `path` inside nested mappings and lists; E_REF_NOT_FOUND naming the missing segment."""
    cur = obj
    for i, seg in enumerate(path):
        if isinstance(cur, Mapping):
            if seg in cur:
                cur = cur[seg]
                continue
            if isinstance(seg, int) and str(seg) in cur:
                cur = cur[str(seg)]
                continue
            import difflib

            keys = [str(k) for k in cur]
            close = difflib.get_close_matches(str(seg), keys, n=3, cutoff=0.6)
            raise CadError(
                "E_REF_NOT_FOUND",
                f"{text or 'reference'}: no {seg!r} at {'.'.join(str(s) for s in path[:i]) or 'the top'}",
                "use a key listed in allowed",
                allowed=keys[:20],
                did_you_mean=close,
            )
        if isinstance(cur, (list, tuple)):
            index = seg if isinstance(seg, int) else (int(seg) if str(seg).isdigit() else None)
            if index is None or not 0 <= index < len(cur):
                raise CadError(
                    "E_REF_NOT_FOUND",
                    f"{text or 'reference'}: index {seg!r} is out of range (length {len(cur)})",
                    "use an index within the list",
                )
            cur = cur[index]
            continue
        raise CadError(
            "E_REF_NOT_FOUND",
            f"{text or 'reference'}: cannot read {seg!r} of a {type(cur).__name__}",
            "check the path",
        )
    return cur
